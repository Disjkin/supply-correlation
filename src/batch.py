import asyncio
import json
import random
from pathlib import Path
from typing import AsyncIterator

import httpx

from src.config import settings
from src.schemas import QueryItem, SplitResult
from src.splitter import build_messages, parse_response


def load_jsonl(path: Path) -> list[QueryItem]:
    items = []
    with open(path, encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if not line:
                continue
            data = json.loads(line)
            items.append(QueryItem(**data))
    return items


def dump_jsonl(path: Path, results: list):
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        for r in results:
            if hasattr(r, "model_dump_json"):
                f.write(r.model_dump_json(exclude_none=True, ensure_ascii=False) + "\n")
            else:
                f.write(json.dumps(r, ensure_ascii=False) + "\n")


def _is_retryable(exc: Exception) -> bool:
    """判断异常是否可重试：网络错误、限流、服务端错误"""
    if isinstance(exc, (httpx.TimeoutException, httpx.ConnectError)):
        return True
    if isinstance(exc, httpx.HTTPStatusError):
        return exc.response.status_code in (429, 500, 502, 503, 504)
    return False


async def call_llm(
    client: httpx.AsyncClient,
    item: QueryItem,
    api_key: str,
    model: str,
    base_url: str,
    max_retries: int = 3,
) -> SplitResult:
    url = f"{base_url.rstrip('/')}/chat/completions"
    messages = build_messages(item.query)

    request_body = {
        "model": model,
        "messages": messages,
        "temperature": 0.6,
        "response_format": {"type": "json_object"},
        "thinking": {"type": "enabled"},
        "reasoning_effort": "high",
    }

    last_error = None
    for attempt in range(max_retries + 1):
        try:
            resp = await client.post(
                url,
                json=request_body,
                headers={"Authorization": f"Bearer {api_key}"},
                timeout=120,
            )
            resp.raise_for_status()
            data = resp.json()
            message = data["choices"][0]["message"]
            # 思考模式下，reasoning_content 存放思考过程，content 存放最终答案
            raw = message.get("content") or message.get("reasoning_content", "")
            parsed = parse_response(raw)
            return SplitResult(
                id=item.id,
                query=item.query,
                subject=parsed.get("subject"),
                address=parsed.get("address"),
                time=parsed.get("time"),
                condition=parsed.get("condition"),
            )
        except Exception as e:
            last_error = e
            if attempt < max_retries and _is_retryable(e):
                wait = (2 ** attempt) + random.uniform(0, 1)
                await asyncio.sleep(wait)
            else:
                break

    return SplitResult(id=item.id, query=item.query, error=str(last_error))


async def batch_process(
    items: list[QueryItem],
    api_key: str | None = None,
    model: str | None = None,
    base_url: str | None = None,
    max_concurrency: int | None = None,
) -> AsyncIterator[SplitResult]:
    key = api_key or settings.API_KEY
    mdl = model or settings.API_MODEL
    url = base_url or settings.API_BASE_URL
    sem = asyncio.Semaphore(max_concurrency or settings.MAX_CONCURRENCY)

    async with httpx.AsyncClient() as client:
        async def process_one(item: QueryItem) -> SplitResult:
            async with sem:
                return await call_llm(client, item, key, mdl, url)

        tasks = [process_one(item) for item in items]
        for coro in asyncio.as_completed(tasks):
            yield await coro
