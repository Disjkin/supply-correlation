from pydantic import BaseModel, Field
from typing import Optional


class QueryItem(BaseModel):
    id: str
    query: str


class SplitResult(BaseModel):
    id: str
    query: str
    subject: Optional[str] = None
    address: Optional[str] = None
    time: Optional[str] = None
    condition: Optional[str] = None
    error: Optional[str] = None


class BatchConfig(BaseModel):
    max_concurrency: int = 10
    api_base_url: Optional[str] = None
    api_key: Optional[str] = None
    api_model: Optional[str] = None
