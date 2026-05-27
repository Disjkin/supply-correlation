import json
import uuid
import shutil
from pathlib import Path

from fastapi import FastAPI, UploadFile, File, Form, HTTPException
from fastapi.responses import FileResponse, HTMLResponse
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


@app.post("/split/batch")
async def split_batch(
    file: UploadFile = File(...),
    api_key: str | None = Form(None),
    api_model: str | None = Form(None),
    api_base_url: str | None = Form(None),
    max_concurrency: int = Form(10),
):
    if not file.filename or not file.filename.endswith(".jsonl"):
        raise HTTPException(400, "只支持 .jsonl 文件")

    # Save uploaded file
    task_id = uuid.uuid4().hex[:12]
    upload_path = settings.UPLOAD_DIR / f"{task_id}_{file.filename}"
    settings.UPLOAD_DIR.mkdir(exist_ok=True)

    with open(upload_path, "wb") as f:
        shutil.copyfileobj(file.file, f)

    items = load_jsonl(upload_path)
    if not items:
        raise HTTPException(400, "JSONL 文件为空或格式错误")

    # Process
    results = []
    async for result in batch_process(
        items,
        api_key=api_key,
        model=api_model,
        base_url=api_base_url,
        max_concurrency=max_concurrency,
    ):
        results.append(result)

    # Write result
    result_path = settings.RESULT_DIR / f"{task_id}_result.jsonl"
    settings.RESULT_DIR.mkdir(exist_ok=True)
    dump_jsonl(result_path, results)

    # Stats
    success = sum(1 for r in results if not r.error)
    failed = sum(1 for r in results if r.error)

    return {
        "task_id": task_id,
        "total": len(results),
        "success": success,
        "failed": failed,
        "result_url": f"/split/result/{result_path.name}",
    }


@app.get("/split/result/{filename}")
async def download_result(filename: str):
    path = settings.RESULT_DIR / filename
    if not path.exists():
        raise HTTPException(404, "结果文件不存在或已过期")
    return FileResponse(path, media_type="application/octet-stream", filename=filename)


@app.post("/split/single")
async def split_single(query: str = Form(...)):
    import httpx
    from src.splitter import build_messages, parse_response

    async with httpx.AsyncClient() as client:
        resp = await client.post(
            f"{settings.API_BASE_URL.rstrip('/')}/chat/completions",
            json={
                "model": settings.API_MODEL,
                "messages": build_messages(query),
                "temperature": 0.01,
                "response_format": {"type": "json_object"},
            },
            headers={"Authorization": f"Bearer {settings.API_KEY}"},
            timeout=30,
        )
        resp.raise_for_status()
        raw = resp.json()["choices"][0]["message"]["content"]
        parsed = parse_response(raw)
    return {"query": query, **parsed}
