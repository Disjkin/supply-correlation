import os
from pathlib import Path
from dotenv import load_dotenv

load_dotenv(Path(__file__).resolve().parent.parent / ".env")


class Settings:
    API_BASE_URL: str = os.getenv("API_BASE_URL", "https://api.deepseek.com")
    API_KEY: str = os.getenv("API_KEY", "")
    API_MODEL: str = os.getenv("API_MODEL", "deepseek-chat")
    MAX_CONCURRENCY: int = int(os.getenv("MAX_CONCURRENCY", "10"))

    UPLOAD_DIR: Path = Path(__file__).resolve().parent.parent / "uploads"
    RESULT_DIR: Path = Path(__file__).resolve().parent.parent / "results"


settings = Settings()
