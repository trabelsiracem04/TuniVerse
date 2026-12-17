"""RAG pipeline: question -> hybrid retrieval -> grounded Gemini answer, as events.

Yields dicts (the route turns them into SSE):
    {"type": "sources", "places": [...]}     up to 5 places (or a few per part), sorted by rating
    {"type": "notice",  "message": "..."}    only if filters were relaxed
    {"type": "token",   "content": "..."}    answer text pieces
    {"type": "cited",   "ids": [...]}        places the answer actually names
    {"type": "error",   "message": "..."}    on failure
The service layer adds "done" and saves the conversation.

While the search runs, the router (app.rag.router) lets the model decide whether the
message needs places at all: small talk is answered directly with no "sources" event,
off-topic messages get the standard refusal, and the search result is then dropped.
"""
from __future__ import annotations

import asyncio
import re
import time
from dataclasses import dataclass, field, replace
from typing import AsyncGenerator

from sqlalchemy.orm import Session

from app.core.config import settings
from app.rag.generator import (
    CHAT_PROMPT,
    AnswerCleaner,
    NO_INFO_MESSAGE,
    OFF_TOPIC_MESSAGE,
    build_user_turn,
    strip_labels,
    stream_llm,
)
from app.rag.query_parser import (
    ParsedQuery,
    SearchPart,
    build_place_index,
    is_follow_up,
    normalize,
    parse_query,
)
from app.rag.router import decide_route, is_small_talk
from app.rag.retriever import TOP_K, RetrievalResult, retrieve_relevant_places
from app.services.place_service import get_filter_options, get_place_names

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


@dataclass
class SearchPlan:
    parts: list[SearchPart]
    excluded: list[str] = field(default_factory=list)
    excluded_regions: list[str] = field(default_factory=list)
    wants_best: bool = False
    limit: int | None = None       # places asked for, per part
    follow_up_to: str | None = None  # the earlier question this one continues

    @property
    def is_split(self) -> bool:
        return len(self.parts) > 1


def _plan_search(
    message: str,
    history: list[dict],
    ui_city: str | None,
    ui_category: str | None,
    known_cities: list[str],
    known_categories: list[str],
    place_index: dict[str, set[str]] | None = None,
) -> SearchPlan:
    """Decide filters + search text, carrying filters over for follow-up questions only."""

    def parse(text: str) -> ParsedQuery:
        return parse_query(text, known_cities, known_categories, place_index)

    parsed = parse(message)
    parts = parsed.parts
    excluded, excluded_regions = list(parsed.excluded), list(parsed.excluded_regions)
    follow_up_to = None
    has_location = bool(parsed.cities or parsed.nearby or parsed.regions)
    # "outside Sousse?" on its own narrows the previous question; a full sentence does not
    only_excludes = (
        bool(excluded or excluded_regions)
        and not parsed.categories
        and len(message.split()) <= 4
    )

    if (not parsed.has_filters and is_follow_up(message)) or only_excludes:
        # "and cheaper ones?", "not in Sousse": build on the question it follows
        found = _previous_question(history, parse)
        if found:
            follow_up_to, previous = found
            excluded = list(dict.fromkeys([*previous.excluded, *excluded]))
            excluded_regions = list(dict.fromkeys([*previous.excluded_regions, *excluded_regions]))
            parts = [
                _continue_part(part, parsed.parts[0] if has_location else None, message, excluded)
                for part in (previous.parts[:1] if has_location else previous.parts)
            ]

    # UI filters (Explore filter bar) only fill gaps; typed text wins
    if len(parts) == 1 and not parsed.has_filters:
        part = parts[0]
        if not (part.cities or part.nearby or part.regions) and ui_city and ui_city not in excluded:
            part = replace(part, cities=[ui_city])
        if not part.categories and ui_category:
            part = replace(part, categories=[ui_category])
        parts = [part]

    return SearchPlan(
        parts, excluded, excluded_regions, parsed.wants_best, parsed.limit, follow_up_to
    )


def _previous_question(history: list[dict], parse) -> tuple[str, ParsedQuery] | None:
    """The question a follow-up refers to: skips earlier follow-ups that had no filters."""
    for text in reversed([m["content"] for m in history if m["role"] == "user"]):
        previous = parse(text)
        if previous.has_filters or not is_follow_up(text):
            return text, previous
    return None


def _continue_part(
    part: SearchPart, location: SearchPart | None, message: str, excluded: list[str]
) -> SearchPart:
    """The previous search, plus the new message (and its location, if it gave one)."""
    text = f"{part.text} {message}"
    if location:
        return replace(location, categories=part.categories, text=text)
    # "Beaches in Sousse", then "not in Sousse": look around Sousse instead
    dropped = [c for c in part.cities if c in excluded]
    return replace(
        part,
        cities=[c for c in part.cities if c not in excluded],
        nearby=part.nearby + dropped if len(dropped) == len(part.cities) else part.nearby,
        text=text,
    )


PLACE_INDEX_TTL = 600  # seconds; places rarely change


@dataclass
class _PlaceNames:
    index: dict[str, set[str]]       # see build_place_index
    ids: list[tuple[int, str]]       # (id, normalized name)
    loaded_at: float


_place_names: _PlaceNames | None = None


def _get_place_names(db: Session, known_cities: list[str]) -> _PlaceNames:
    global _place_names
    now = time.monotonic()
    if _place_names is None or now - _place_names.loaded_at > PLACE_INDEX_TTL:
        rows = get_place_names(db)
        _place_names = _PlaceNames(
            index=build_place_index(((name, city) for _, name, city in rows), known_cities),
            ids=[(place_id, normalize(name)) for place_id, name, _ in rows],
            loaded_at=now,
        )
    return _place_names


MORE_RE = re.compile(r"\b(?:another|more|else|others?|different)\b")


def _already_shown(message: str, history: list[dict], names: _PlaceNames) -> set[int]:
    """For "another one" / "what else": places named in earlier answers."""
    if not MORE_RE.search(normalize(message)):
        return set()
    answers = " ".join(m["content"] for m in history if m["role"] == "assistant")
    answers = f" {normalize(answers)} "
    return {place_id for place_id, name in names.ids if name and f" {name} " in answers}


def _places_per_part(plan: SearchPlan) -> int:
    if plan.limit:
        return plan.limit
    if plan.is_split:
        return 3 if len(plan.parts) == 2 else 2
    return TOP_K


def _retrieve(db: Session, plan: SearchPlan, exclude_ids: set[int]) -> list[RetrievalResult]:
    """One search per part."""
    return [
        retrieve_relevant_places(
            db, part.text, part.cities, part.categories,
            # in a whole region, or when only a few places are wanted, text similarity
            # alone picks obscure places: rating and popularity count too
            wants_best=plan.wants_best or bool(part.regions) or plan.limit is not None,
            top_k=_places_per_part(plan),
            nearby=part.nearby,
            regions=part.regions,
            excluded_cities=plan.excluded,
            excluded_regions=plan.excluded_regions,
            exclude_ids=exclude_ids,
        )
        for part in plan.parts
    ]


async def _search(
    db: Session,
    message: str,
    history: list[dict],
    ui_city: str | None,
    ui_category: str | None,
) -> tuple[SearchPlan, list[RetrievalResult]]:
    """Plan and run the place search for this message."""
    options = await asyncio.to_thread(get_filter_options, db)
    names = await asyncio.to_thread(_get_place_names, db, options["cities"])
    plan = _plan_search(
        message, history, ui_city, ui_category,
        options["cities"], options["categories"], names.index,
    )
    shown = _already_shown(message, history, names)
    results = await asyncio.to_thread(_retrieve, db, plan, shown)
    return plan, results


async def stream_rag_response(
    db: Session,
    message: str,
    history: list[dict],
    ui_city: str | None = None,
    ui_category: str | None = None,
) -> AsyncGenerator[dict, None]:
    message = clean_message(message)
    history = history[-HISTORY_LIMIT:]

    search: asyncio.Task | None = None
    try:
        # Guardrail layer 1: the model decides if this message needs a place search.
        # Obvious small talk is routed instantly; otherwise the search starts at the same
        # time as the router, so a place question doesn't wait for the routing call.
        if not message or is_small_talk(message):
            route = "chat"
        else:
            search = asyncio.create_task(
                _search(db, message, history, ui_city, ui_category)
            )
            route = await decide_route(message, history)

        if route != "search":
            if route == "off_topic":
                yield {"type": "token", "content": OFF_TOPIC_MESSAGE}
            else:
                async for piece in stream_llm(
                    history, message, CHAT_PROMPT, max_output_tokens=150
                ):
                    text = strip_labels(piece)
                    if text:
                        yield {"type": "token", "content": text}
            return

        plan, results = await search

        # the same place can match two overlapping parts
        places = list({p.id: p for r in results for p in r.places}.values())

        # Guardrail layer 2: nothing in the database is close to this question.
        if not places or (
            not any(r.filtered for r in results)
            and max(r.best_similarity for r in results) < settings.WEAK_MATCH_CUTOFF
        ):
            yield {"type": "token", "content": NO_INFO_MESSAGE}
            return

        yield {"type": "sources", "places": [place_to_source(p) for p in places]}
        notice = " ".join(dict.fromkeys(r.notice for r in results if r.notice)) or None
        if notice:
            yield {"type": "notice", "message": notice}

        groups = (
            [(part.label, r.places) for part, r in zip(plan.parts, results)]
            if plan.is_split
            else None
        )
        user_turn = build_user_turn(
            message, places, notice, groups, plan.limit, plan.follow_up_to
        )

        answer_parts: list[str] = []
        cleaner = AnswerCleaner()
        async for piece in stream_llm(history, user_turn):
            text = cleaner.feed(piece)
            if text:
                answer_parts.append(text)
                yield {"type": "token", "content": text}
            if cleaner.refused:
                break
        rest = cleaner.finish()
        if rest:
            answer_parts.append(rest)
            yield {"type": "token", "content": rest}

        # a refusal names no place, so this also removes the place cards
        yield {"type": "cited", "ids": find_cited_ids("".join(answer_parts), places)}
    except Exception as exc:  # noqa: BLE001
        yield {"type": "error", "message": "Sorry, something went wrong. Please try again."}
        # keep the real reason in the server log, not in the user-facing message
        print(f"[rag] pipeline error: {exc.__class__.__name__}: {exc}")
    finally:
        if search is not None and not search.done():
            # an unused search still runs in a thread on `db`: let it end before the
            # caller closes the session; its result and errors are not needed
            await asyncio.gather(search, return_exceptions=True)
        elif search is not None and not search.cancelled():
            search.exception()  # mark a failed, unused search as handled
