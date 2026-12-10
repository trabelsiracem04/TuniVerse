"""Embedding helpers for the TuniVerse RAG pipeline.

Model: BAAI/bge-base-en-v1.5 (768 dims), run locally with sentence-transformers.
Vectors are L2-normalised, so cosine similarity == dot product.

See docs/RAG_Design_Decisions.md (section 8) for what goes into a place's text.
"""
from __future__ import annotations

import re
import threading
from typing import Iterable, Sequence

from app.core.config import settings

# bge models want this instruction on *queries* only (never on documents).
BGE_QUERY_PREFIX = "Represent this sentence for searching relevant passages: "

_model = None
_model_lock = threading.Lock()


def get_model():
    """Load the embedding model once (thread-safe) and reuse it."""
    global _model
    if _model is None:
        with _model_lock:
            if _model is None:
                from sentence_transformers import SentenceTransformer

                _model = SentenceTransformer(settings.EMBEDDING_MODEL, device="cpu")
    return _model


def warmup() -> None:
    """Call at server start so the first chat request does not pay the load cost."""
    get_model().encode(["warmup"], normalize_embeddings=True)


def embed_query(text: str) -> list[float]:
    """Embed a user question (adds the bge query instruction)."""
    vec = get_model().encode(BGE_QUERY_PREFIX + text, normalize_embeddings=True)
    return vec.tolist()


def embed_documents(texts: Sequence[str], batch_size: int = 32) -> list[list[float]]:
    """Embed place texts (no instruction prefix)."""
    vecs = get_model().encode(
        list(texts),
        batch_size=batch_size,
        normalize_embeddings=True,
        show_progress_bar=False,
    )
    return [v.tolist() for v in vecs]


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
