import asyncio
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from app.api.v1 import api_router
from app.core.config import settings
from app.rag.embeddings import warmup


@asynccontextmanager
async def lifespan(_: FastAPI):
    # Load the embedding model once at startup so the first chat request is fast.
    await asyncio.to_thread(warmup)
    yield


app = FastAPI(
    title="TuniVerse API",
    description="AI-Powered Tourism Platform for Tunisia",
    version="1.0.0",
    lifespan=lifespan,
)

app.add_middleware(
    CORSMiddleware,
    # Local dev origins by default; on Render set CORS_ORIGINS to the Vercel URL(s).
    allow_origins=settings.cors_origins_list,
    allow_origin_regex=settings.CORS_ORIGIN_REGEX or None,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

# Register all v1 API endpoints
app.include_router(api_router, prefix="/api/v1")


@app.get("/health", tags=["Health"])
def health():
    return {"status": "ok", "app": "TuniVerse API"}
