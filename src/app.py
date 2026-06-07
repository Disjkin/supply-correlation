import json
import time
import uuid
import shutil
import asyncio
from datetime import datetime
from pathlib import Path

from fastapi import FastAPI, UploadFile, File, Form, HTTPException
from fastapi.responses import FileResponse, HTMLResponse, StreamingResponse
from fastapi.middleware.cors import CORSMiddleware

from src.config import settings
from src.batch import load_jsonl, dump_jsonl, batch_process
from src.schemas import BatchConfig

app = FastAPI(title="Query Splitter", version="1.0.0")

HTML_PATH = Path(__file__).parent / "templates" / "index.html"


@app.get("/")
async def index():
    return HTMLResponse(HTML_PATH.read_text(encoding="utf-8"))


app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_methods=["*"],
    allow_headers=["*"],
)


# ---------- 单条拆分（支持前端传入模型配置） ----------

@app.post("/split/single")
async def split_single(
    query: str = Form(...),
    api_base_url: str | None = Form(None),
    api_key: str | None = Form(None),
    api_model: str | None = Form(None),
):
    import httpx
    from src.splitter import build_messages, parse_response

    base_url = api_base_url or settings.API_BASE_URL
    key = api_key or settings.API_KEY
    model = api_model or settings.API_MODEL

    async with httpx.AsyncClient() as client:
        resp = await client.post(
            f"{base_url.rstrip('/')}/chat/completions",
            json={
                "model": model,
                "messages": build_messages(query),
                "temperature": 0.6,
                "response_format": {"type": "json_object"},
                "thinking": {"type": "enabled"},
                "reasoning_effort": "high",
            },
            headers={"Authorization": f"Bearer {key}"},
            timeout=120,
        )
        resp.raise_for_status()
        message = resp.json()["choices"][0]["message"]
        raw = message.get("content") or message.get("reasoning_content", "")
        parsed = parse_response(raw)
    return {"query": query, **parsed}


# ---------- 批量处理（SSE 实时进度） ----------

def _save_log(task_id: str, total: int, success: int, failed: int,
              duration: float, filename: str, failed_items: list[dict]):
    """将批跑记录写入 results/_logs.json"""
    log_path = settings.RESULT_DIR / "_logs.json"
    settings.RESULT_DIR.mkdir(exist_ok=True)

    logs = []
    if log_path.exists():
        try:
            logs = json.loads(log_path.read_text(encoding="utf-8"))
        except Exception:
            logs = []

    logs.insert(0, {
        "task_id": task_id,
        "time": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        "duration": round(duration, 1),
        "total": total,
        "success": success,
        "failed": failed,
        "failed_items": failed_items,
        "result_file": filename,
    })

    log_path.write_text(json.dumps(logs[:100], ensure_ascii=False, indent=2), encoding="utf-8")


@app.get("/split/batch/stream")
async def batch_stream(
    file_name: str = "",
    api_key: str | None = None,
    api_model: str | None = None,
    api_base_url: str | None = None,
    max_concurrency: int = 3,
):
    """SSE 端点：前端先上传文件到 /split/batch/upload，再通过此接口流式获取进度。"""
    # 此接口不直接用，保留给未来扩展
    pass


@app.post("/split/batch/upload")
async def batch_upload(file: UploadFile = File(...)):
    """上传文件并返回 task_id，供 SSE 接口使用。"""
    if not file.filename or not file.filename.endswith(".jsonl"):
        raise HTTPException(400, "只支持 .jsonl 文件")

    task_id = uuid.uuid4().hex[:12]
    settings.UPLOAD_DIR.mkdir(exist_ok=True)
    upload_path = settings.UPLOAD_DIR / f"{task_id}_{file.filename}"

    with open(upload_path, "wb") as f:
        shutil.copyfileobj(file.file, f)

    items = load_jsonl(upload_path)
    if not items:
        raise HTTPException(400, "JSONL 文件为空或格式错误")

    return {"task_id": task_id, "total": len(items)}


@app.post("/split/batch/run")
async def batch_run(
    task_id: str = Form(...),
    total: int = Form(...),
    api_key: str | None = Form(None),
    api_model: str | None = Form(None),
    api_base_url: str | None = Form(None),
    max_concurrency: int = Form(3),
):
    """SSE 流式批跑：实时推送每条结果的进度。"""
    matches = list(settings.UPLOAD_DIR.glob(f"{task_id}_*"))
    if not matches:
        raise HTTPException(404, "上传文件不存在，请重新上传")
    items = load_jsonl(matches[0])

    # 先收集所有结果
    start_time = time.time()
    results = []
    async for item in batch_process(
        items, api_key=api_key, model=api_model,
        base_url=api_base_url, max_concurrency=max_concurrency,
    ):
        results.append(item)

    duration = time.time() - start_time

    # 写结果文件和日志
    result_filename = f"{task_id}_result.jsonl"
    result_path = settings.RESULT_DIR / result_filename
    settings.RESULT_DIR.mkdir(exist_ok=True)
    dump_jsonl(result_path, results)

    success_count = sum(1 for r in results if not r.error)
    failed_count = sum(1 for r in results if r.error)
    failed_items = [{"id": r.id, "query": r.query, "error": r.error} for r in results if r.error]
    _save_log(task_id, total, success_count, failed_count, duration, result_filename, failed_items)

    # 构造事件序列：每条进度 + 最终 done
    events = []
    for i, r in enumerate(results, 1):
        events.append({
            "type": "progress", "done": i, "total": total,
            "success": sum(1 for x in results[:i] if not x.error),
            "failed": sum(1 for x in results[:i] if x.error),
            "current_id": r.id, "current_error": r.error,
        })
    events.append({
        "type": "done", "task_id": task_id, "total": total,
        "success": success_count, "failed": failed_count,
        "duration": round(duration, 1), "result_file": result_filename,
        "failed_items": failed_items,
    })

    async def event_stream():
        for ev in events:
            yield f"data: {json.dumps(ev, ensure_ascii=False)}\n\n"

    return StreamingResponse(event_stream(), media_type="text/event-stream")


# ---------- 失败重试 ----------

@app.post("/split/batch/retry")
async def batch_retry(
    task_id: str = Form(...),
    api_key: str | None = Form(None),
    api_model: str | None = Form(None),
    api_base_url: str | None = Form(None),
    max_concurrency: int = Form(3),
):
    """SSE 流式重试：读取上次失败项重新跑，结果与成功项合并覆盖写入。"""
    result_filename = f"{task_id}_result.jsonl"
    result_path = settings.RESULT_DIR / result_filename
    if not result_path.exists():
        raise HTTPException(404, "结果文件不存在")

    # 读取上次全部结果，分离成功和失败
    old_results = []
    with open(result_path, encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if line:
                old_results.append(json.loads(line))

    successes = [r for r in old_results if not r.get("error")]
    failed = [r for r in old_results if r.get("error")]

    if not failed:
        raise HTTPException(400, "没有失败项需要重试")

    # 先收集重试结果
    from src.schemas import QueryItem
    retry_items = [QueryItem(id=r["id"], query=r["query"]) for r in failed]
    retry_total = len(retry_items)

    start_time = time.time()
    new_results = []
    async for item in batch_process(
        retry_items, api_key=api_key, model=api_model,
        base_url=api_base_url, max_concurrency=max_concurrency,
    ):
        new_results.append(item)
    duration = time.time() - start_time

    # 合并：原成功项 + 重试新结果
    retry_map = {r.id: r.model_dump(exclude_none=True) for r in new_results}
    merged = list(successes)
    for r in failed:
        merged.append(retry_map.get(r["id"], r))

    # 写文件和日志
    dump_jsonl(result_path, merged)

    ok_count = sum(1 for r in new_results if not r.error)
    fail_count = sum(1 for r in new_results if r.error)
    still_failed = [{"id": r.id, "query": r.query, "error": r.error} for r in new_results if r.error]

    total_all = len(merged)
    success_all = sum(1 for r in merged if not r.get("error"))
    failed_all = sum(1 for r in merged if r.get("error"))
    _save_log(task_id, total_all, success_all, failed_all, duration, result_filename, still_failed)

    # 构造事件序列
    events = []
    for i, r in enumerate(new_results, 1):
        events.append({
            "type": "progress", "done": i, "total": retry_total,
            "success": sum(1 for x in new_results[:i] if not x.error),
            "failed": sum(1 for x in new_results[:i] if x.error),
            "current_id": r.id, "current_error": r.error,
        })
    events.append({
        "type": "done", "task_id": task_id, "total": total_all,
        "success": success_all, "failed": failed_all,
        "retry_total": retry_total, "retry_success": ok_count, "retry_failed": fail_count,
        "duration": round(duration, 1), "result_file": result_filename,
        "failed_items": still_failed,
    })

    async def event_stream():
        for ev in events:
            yield f"data: {json.dumps(ev, ensure_ascii=False)}\n\n"

    return StreamingResponse(event_stream(), media_type="text/event-stream")


# ---------- 保留旧接口兼容 ----------

@app.post("/split/batch")
async def split_batch(
    file: UploadFile = File(...),
    api_key: str | None = Form(None),
    api_model: str | None = Form(None),
    api_base_url: str | None = Form(None),
    max_concurrency: int = Form(3),
):
    if not file.filename or not file.filename.endswith(".jsonl"):
        raise HTTPException(400, "只支持 .jsonl 文件")

    task_id = uuid.uuid4().hex[:12]
    upload_path = settings.UPLOAD_DIR / f"{task_id}_{file.filename}"
    settings.UPLOAD_DIR.mkdir(exist_ok=True)

    with open(upload_path, "wb") as f:
        shutil.copyfileobj(file.file, f)

    items = load_jsonl(upload_path)
    if not items:
        raise HTTPException(400, "JSONL 文件为空或格式错误")

    start_time = time.time()
    results = []
    async for result in batch_process(
        items,
        api_key=api_key,
        model=api_model,
        base_url=api_base_url,
        max_concurrency=max_concurrency,
    ):
        results.append(result)

    duration = time.time() - start_time
    result_filename = f"{task_id}_result.jsonl"
    result_path = settings.RESULT_DIR / result_filename
    settings.RESULT_DIR.mkdir(exist_ok=True)
    dump_jsonl(result_path, results)

    success = sum(1 for r in results if not r.error)
    failed = sum(1 for r in results if r.error)
    failed_items = [{"id": r.id, "query": r.query, "error": r.error} for r in results if r.error]

    _save_log(task_id, len(results), success, failed, duration, result_filename, failed_items)

    return {
        "task_id": task_id,
        "total": len(results),
        "success": success,
        "failed": failed,
        "duration": round(duration, 1),
        "result_url": f"/split/result/{result_filename}",
    }


# ---------- 结果下载 & 日志 ----------

@app.get("/split/result/{filename}")
async def download_result(filename: str):
    path = settings.RESULT_DIR / filename
    if not path.exists():
        raise HTTPException(404, "结果文件不存在或已过期")
    return FileResponse(path, media_type="application/octet-stream", filename=filename)


@app.get("/split/result/view/{filename}")
async def view_result(filename: str):
    """返回结果文件内容为 JSON 数组，供前端内联展示。"""
    path = settings.RESULT_DIR / filename
    if not path.exists():
        raise HTTPException(404, "结果文件不存在或已过期")
    items = []
    with open(path, encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if line:
                items.append(json.loads(line))
    return items


@app.get("/logs")
async def get_logs():
    log_path = settings.RESULT_DIR / "_logs.json"
    if not log_path.exists():
        return []
    try:
        return json.loads(log_path.read_text(encoding="utf-8"))
    except Exception:
        return []
