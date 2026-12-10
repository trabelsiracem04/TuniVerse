from pathlib import Path
from pydantic_settings import BaseSettings

BACKEND_ENV = Path(__file__).resolve().parent.parent.parent / ".env"
ROOT_ENV = Path(__file__).resolve().parent.parent.parent.parent / ".env"
ENV_FILE = BACKEND_ENV if BACKEND_ENV.exists() else ROOT_ENV


class Settings(BaseSettings):
    DATABASE_URL: str
    SECRET_KEY: str
    ENVIRONMENT: str = "development"

    # RAG / AI
    GEMINI_API_KEY: str = ""
    LLM_MODEL: str = "gemini-3.5-flash-lite"
    # Tried when LLM_MODEL stays unavailable (503/429) before any text was sent. Empty = no fallback.
    LLM_FALLBACK_MODEL: str = "gemini-3.1-flash-lite"
    EMBEDDING_MODEL: str = "BAAI/bge-base-en-v1.5"
    EMBEDDING_DIM: int = 768
    # Best cosine similarity below which an unfiltered question is refused without
    # calling the LLM. PLACEHOLDER: tune with the Step 7 test questions.
    WEAK_MATCH_CUTOFF: float = 0.45

    class Config:
        env_file = str(ENV_FILE)
        extra = "ignore"


settings = Settings()
