import asyncio
import json
from pathlib import Path
from typing import AsyncIterator

import httpx

from src.config import settings
from src.schemas import QueryItem, SplitResult
from src.splitter import build_messages, parse_response

API_URL = f"{settings.API_BASE_URL.rstrip('/')}/chat/completions"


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


def dump_jsonl(path: Path, results: list[SplitResult]):
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        for r in results:
            f.write(r.model_dump_json(exclude_none=True, ensure_ascii=False) + "\n")


async def call_llm(client: httpx.AsyncClient, item: QueryItem, api_key: str, model: str, base_url: str) -> SplitResult:
    url = f"{base_url.rstrip('/')}/chat/completions"
    messages = build_messages(item.query)
    try:
        resp = await client.post(
            url,
            json={
                "model": model,
                "messages": messages,
                "temperature": 0.01,
                "response_format": {"type": "json_object"},
            },
            headers={"Authorization": f"Bearer {api_key}"},
            timeout=60,
        )
        resp.raise_for_status()
        data = resp.json()
        raw = data["choices"][0]["message"]["content"]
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
        return SplitResult(id=item.id, query=item.query, error=str(e))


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
