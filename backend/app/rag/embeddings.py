"""Embedding helpers for the TuniVerse RAG pipeline.

Model: BAAI/bge-base-en-v1.5 (768 dims), run locally on CPU.
Vectors are L2-normalised, so cosine similarity == dot product.

Two backends for the same model (settings.EMBEDDING_BACKEND):
- "local" (default): sentence-transformers + torch. Used in development.
- "cloudflare": Cloudflare Workers AI (@cf/baai/bge-base-en-v1.5) over HTTPS, so no
  model is loaded in RAM (fits the Render free instance). We ask for CLS pooling
  (what sentence-transformers uses for bge) and L2-normalise ourselves, so vectors
  match the ones stored by the local backend. The query prefix is added by us.

See docs/RAG_Design_Decisions.md (section 8) for what goes into a place's text.
"""
from __future__ import annotations

import re
import threading
import time
from typing import Iterable, Sequence

from app.core.config import settings

# bge models want this instruction on *queries* only (never on documents).
BGE_QUERY_PREFIX = "Represent this sentence for searching relevant passages: "

_model = None
_model_lock = threading.Lock()


def _backend() -> str:
    return (settings.EMBEDDING_BACKEND or "local").strip().lower()


def get_model():
    """Load the local embedding model once (thread-safe) and reuse it."""
    global _model
    if _model is None:
        with _model_lock:
            if _model is None:
                from sentence_transformers import SentenceTransformer

                _model = SentenceTransformer(settings.EMBEDDING_MODEL, device="cpu")
    return _model


def _normalize(vec) -> list[float]:
    import numpy as np

    arr = np.asarray(vec, dtype=np.float32)
    norm = float(np.linalg.norm(arr))
    return (arr / norm if norm > 0 else arr).tolist()


CLOUDFLARE_MAX_BATCH = 100
_http = None


class EmbeddingError(RuntimeError):
    """The remote embedding service failed (the message never contains secrets)."""


def _cloudflare_embed(texts: list[str]) -> list[list[float]]:
    """Embed texts with Cloudflare Workers AI (CLS pooling, then L2 norm)."""
    global _http
    import requests

    if not settings.CLOUDFLARE_ACCOUNT_ID or not settings.CLOUDFLARE_API_TOKEN:
        raise EmbeddingError("CLOUDFLARE_ACCOUNT_ID / CLOUDFLARE_API_TOKEN are not set")
    if _http is None:
        _http = requests.Session()

    url = (
        "https://api.cloudflare.com/client/v4/accounts/"
        f"{settings.CLOUDFLARE_ACCOUNT_ID}/ai/run/{settings.CLOUDFLARE_EMBEDDING_MODEL}"
    )
    headers = {"Authorization": f"Bearer {settings.CLOUDFLARE_API_TOKEN}"}
    out: list[list[float]] = []
    for start in range(0, len(texts), CLOUDFLARE_MAX_BATCH):
        chunk = texts[start : start + CLOUDFLARE_MAX_BATCH]
        last_error = "unknown error"
        for attempt in range(3):  # 1 try + 2 retries
            try:
                resp = _http.post(
                    url,
                    headers=headers,
                    json={"text": chunk, "pooling": "cls"},
                    timeout=settings.EMBEDDING_TIMEOUT,
                )
                if resp.status_code == 200:
                    data = resp.json()["result"]["data"]
                    if len(data) != len(chunk):
                        raise EmbeddingError("Cloudflare returned the wrong number of vectors")
                    out.extend(_normalize(v) for v in data)
                    break
                last_error = f"HTTP {resp.status_code}"
                if resp.status_code not in (408, 429) and resp.status_code < 500:
                    break  # auth / bad request: retrying will not help
            except requests.RequestException as exc:
                last_error = type(exc).__name__
            time.sleep(0.5 * 2**attempt)
        else:
            raise EmbeddingError(f"Cloudflare embedding failed: {last_error}")
        if len(out) != start + len(chunk):
            raise EmbeddingError(f"Cloudflare embedding failed: {last_error}")
    return out


def _encode(texts: list[str], batch_size: int) -> list[list[float]]:
    if _backend() == "cloudflare":
        return _cloudflare_embed(texts)
    model = get_model()
    vecs = model.encode(
        texts,
        batch_size=batch_size,
        normalize_embeddings=True,
        show_progress_bar=False,
    )
    return [v.tolist() for v in vecs]


def warmup() -> None:
    """Call at server start so the first chat request does not pay the load cost.

    Remote backends load nothing, so there is nothing to warm up.
    """
    if _backend() == "local":
        _encode(["warmup"], batch_size=1)


def embed_query(text: str) -> list[float]:
    """Embed a user question (adds the bge query instruction)."""
    return _encode([BGE_QUERY_PREFIX + text], batch_size=1)[0]


def embed_documents(texts: Sequence[str], batch_size: int = 32) -> list[list[float]]:
    """Embed place texts (no instruction prefix)."""
    return _encode(list(texts), batch_size=batch_size)


# ---------------------------------------------------------------------------
# Text that gets embedded for each place
# ---------------------------------------------------------------------------

def rating_label(rate: float | None) -> str:
    """Rating as words: embeddings handle raw numbers badly."""
    if rate is None:
        return ""
    if rate >= 4.5:
        return "highly rated, one of the best"
    if rate >= 4.0:
        return "well rated"
    return ""


_NUMBER = re.compile(r"\d+(?:[.,]\d+)?")


def cost_label(cost_estimate: str | None) -> str:
    """Cost as words, derived from the free-text cost_estimate. Empty if unclear."""
    if not cost_estimate:
        return ""
    text = cost_estimate.strip()
    lowered = text.lower()
    if lowered == "free" or lowered.startswith("free"):
        return "free entry"

    numbers = [float(n.replace(",", ".")) for n in _NUMBER.findall(text)]
    if not numbers:
        return ""
    price = max(numbers)

    if "night" in lowered:  # hotels: price per night
        if price < 100:
            return "budget friendly stay"
        if price < 200:
            return "mid-range stay"
        return "upscale, expensive stay"

    # attractions: entry fee in TND
    if price <= 15:
        return "low-cost entry, budget friendly"
    return "paid entry, more expensive"


def build_place_text(place) -> str:
    """Canonical text embedded for a place.

    Included: name, category, sub-category, city, region, description,
    rating label, cost label. NOT included: short_desc, view_count,
    recommendation_score (see RAG_Design_Decisions.md).
    Name, category and city come first because the model reads ~512 tokens.
    """
    category = place.category or ""
    if place.sub_category:
        category = f"{category} ({place.sub_category})"

    location = ", ".join(p for p in (place.city, place.region) if p)

    parts: Iterable[str] = (
        place.name,
        category,
        location,
        rating_label(place.rate),
        cost_label(place.cost_estimate),
        (place.description or "").strip(),
    )
    return " | ".join(p for p in parts if p)

if __name__ == "__main__":
    # Quick check: embed one sentence with the configured backend.
    vec = embed_query("test")
    print(f"Embedding backend {_backend()} OK: {len(vec)} dims")
