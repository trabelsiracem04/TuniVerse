"""RAG pipeline: question -> hybrid retrieval -> grounded Gemini answer, as events.

Yields dicts (the route turns them into SSE):
    {"type": "sources", "places": [...]}     5 places, sorted by rating
    {"type": "notice",  "message": "..."}    only if filters were relaxed
    {"type": "token",   "content": "..."}    answer text pieces
    {"type": "cited",   "ids": [...]}        places the answer actually names
    {"type": "error",   "message": "..."}    on failure
The service layer adds "done" and saves the conversation.
"""
from __future__ import annotations

import asyncio
import re
from typing import AsyncGenerator

from sqlalchemy.orm import Session

from app.core.config import settings
from app.rag.generator import (
    NO_INFO_MESSAGE,
    build_user_turn,
    stream_llm,
)
from app.rag.query_parser import normalize, parse_query
from app.rag.retriever import retrieve_relevant_places
from app.services.place_service import get_filter_options

MAX_MESSAGE_CHARS = 1000
HISTORY_LIMIT = 6

_CONTROL_CHARS = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]")


def clean_message(text: str) -> str:
    """Strip control characters and surrounding whitespace, cap the length."""
    text = _CONTROL_CHARS.sub("", text or "").strip()
    return text[:MAX_MESSAGE_CHARS]


def place_to_source(place) -> dict:
    return {
        "id": place.id,
        "name": place.name,
        "city": place.city,
        "category": place.category,
        "cover_image": place.cover_image,
        "latitude": place.latitude,
        "longitude": place.longitude,
        "rate": place.rate,
    }


def find_cited_ids(answer: str, places) -> list[int]:
    """Place ids whose exact name appears in the answer (accent/case-insensitive)."""
    answer_norm = normalize(answer)
    cited = []
    for p in places:
        name = normalize(p.name)
        if name and re.search(rf"\b{re.escape(name)}\b", answer_norm):
            cited.append(p.id)
    return cited


def _plan_search(
    message: str,
    history: list[dict],
    ui_city: str | None,
    ui_category: str | None,
    known_cities: list[str],
    known_categories: list[str],
):
    """Decide filters + search text, carrying filters over for follow-up questions."""
    parsed = parse_query(message, known_cities, known_categories)
    cities, categories, nearby = list(parsed.cities), list(parsed.categories), list(parsed.nearby)
    search_text = message

    if not cities and not categories and not nearby:
        previous_users = [m["content"] for m in history if m["role"] == "user"]
        if previous_users:
            # follow-up ("and cheaper ones?"): reuse previous filters + question text
            prev = parse_query(previous_users[-1], known_cities, known_categories)
            cities, categories, nearby = list(prev.cities), list(prev.categories), list(prev.nearby)
            search_text = f"{previous_users[-1]} {message}"
        # UI filters (Explore filter bar) only fill gaps; typed text wins
        if not cities and not nearby and ui_city:
            cities = [ui_city]
        if not categories and ui_category:
            categories = [ui_category]

    return cities, categories, nearby, parsed.wants_best, search_text


async def stream_rag_response(
    db: Session,
    message: str,
    history: list[dict],
    ui_city: str | None = None,
    ui_category: str | None = None,
) -> AsyncGenerator[dict, None]:
    message = clean_message(message)
    history = history[-HISTORY_LIMIT:]

    try:
        options = await asyncio.to_thread(get_filter_options, db)
        cities, categories, nearby, wants_best, search_text = _plan_search(
            message, history, ui_city, ui_category,
            options["cities"], options["categories"],
        )

        result = await asyncio.to_thread(
            retrieve_relevant_places, db, search_text, cities, categories, wants_best,
            nearby=nearby,
        )

        # Guardrail layer 2: nothing in the database is close to this question.
        if not result.places or (
            not result.filtered and result.best_similarity < settings.WEAK_MATCH_CUTOFF
        ):
            yield {"type": "token", "content": NO_INFO_MESSAGE}
            return

        yield {"type": "sources", "places": [place_to_source(p) for p in result.places]}
        if result.notice:
            yield {"type": "notice", "message": result.notice}

        answer_parts: list[str] = []
        user_turn = build_user_turn(message, result.places, result.notice)
        async for piece in stream_llm(history, user_turn):
            answer_parts.append(piece)
            yield {"type": "token", "content": piece}

        yield {"type": "cited", "ids": find_cited_ids("".join(answer_parts), result.places)}
    except Exception as exc:  # noqa: BLE001
        yield {"type": "error", "message": "Sorry, something went wrong. Please try again."}
        # keep the real reason in the server log, not in the user-facing message
        print(f"[rag] pipeline error: {exc.__class__.__name__}: {exc}")
