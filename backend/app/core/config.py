from pathlib import Path
from pydantic_settings import BaseSettings

BACKEND_ENV = Path(__file__).resolve().parent.parent.parent / ".env"
ROOT_ENV = Path(__file__).resolve().parent.parent.parent.parent / ".env"
ENV_FILE = BACKEND_ENV if BACKEND_ENV.exists() else ROOT_ENV


class Settings(BaseSettings):
    DATABASE_URL: str
    SECRET_KEY: str
    ENVIRONMENT: str = "development"

    # CORS: comma-separated list of allowed origins (the Vercel URL in production).
    CORS_ORIGINS: str = "http://localhost:5173,http://localhost:3000"
    # Optional regex for extra origins, e.g. Vercel preview URLs:
    # ^https://tuniverse(-[a-z0-9-]+)?\.vercel\.app$
    CORS_ORIGIN_REGEX: str = ""

    # RAG / AI
    GEMINI_API_KEY: str = ""
    LLM_MODEL: str = "gemini-3.5-flash-lite"
    # Tried when LLM_MODEL stays unavailable (503/429) before any text was sent. Empty = no fallback.
    LLM_FALLBACK_MODEL: str = "gemini-3.1-flash-lite"
    EMBEDDING_MODEL: str = "BAAI/bge-base-en-v1.5"
    EMBEDDING_DIM: int = 768
    # "local" = sentence-transformers + torch (dev default, unchanged).
    # "cloudflare" = same bge model on Cloudflare Workers AI (no model in RAM; used on Render).
    EMBEDDING_BACKEND: str = "local"
    CLOUDFLARE_ACCOUNT_ID: str = ""
    CLOUDFLARE_API_TOKEN: str = ""
    CLOUDFLARE_EMBEDDING_MODEL: str = "@cf/baai/bge-base-en-v1.5"
    # Seconds per embedding HTTP call (2 retries on timeouts, 429 and 5xx).
    EMBEDDING_TIMEOUT: float = 15.0
    # Best cosine similarity below which an unfiltered question is refused without
    # calling the LLM. PLACEHOLDER: tune with the Step 7 test questions.
    WEAK_MATCH_CUTOFF: float = 0.45

    @property
    def cors_origins_list(self) -> list[str]:
        return [o.strip().rstrip("/") for o in self.CORS_ORIGINS.split(",") if o.strip()]

    class Config:
        env_file = str(ENV_FILE)
        extra = "ignore"


settings = Settings()
