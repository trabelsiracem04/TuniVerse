"""Hybrid retriever: SQL city/category filter + pgvector cosine ranking.

See docs/RAG_Design_Decisions.md (sections 2, 3 and 7):
- filters are AND'd (cities OR'd among themselves, categories OR'd among themselves)
- no filters -> vector search over all places
- thin/empty result -> relax filters (drop category, then drop city, then none)
  and say so in a notice
- "best/top" questions blend similarity with rating and popularity
- the final top_k are sorted by rating (ties keep relevance order)
"""
from __future__ import annotations

from dataclasses import dataclass, field

from sqlalchemy import and_, func, or_, select
from sqlalchemy.orm import Session

from app.models.place import Place
from app.rag.embeddings import embed_query

TOP_K = 5
MIN_RESULTS = 3          # below this, pad with relaxed-filter results
BEST_POOL = 300          # candidates considered for "best/top" questions
# weights for "best/top" blending: similarity, rating, popularity score
W_SIM, W_RATE, W_SCORE = 0.4, 0.4, 0.2


@dataclass
class RetrievalResult:
    places: list[Place] = field(default_factory=list)      # sorted by rating, desc
    similarities: dict[int, float] = field(default_factory=dict)  # place id -> cosine similarity
    best_similarity: float = 0.0
    filtered: bool = False        # True if a city/category filter produced the exact results
    notice: str | None = None     # set when filters were relaxed


# "near X" = within roughly 100 km of X (a simple lat/lon box at Tunisian latitudes)
NEAR_LAT_DEG = 0.9
NEAR_LON_DEG = 1.1

Box = tuple[float, float]  # (latitude, longitude) centre


def _city_centres(db: Session, cities: list[str]) -> list[Box]:
    """Centre of each city = average coordinates of its places."""
    centres: list[Box] = []
    for city in cities:
        lat, lon = db.execute(
            select(func.avg(Place.latitude), func.avg(Place.longitude)).where(
                func.lower(Place.city) == city.lower()
            )
        ).one()
        if lat is not None and lon is not None:
            centres.append((float(lat), float(lon)))
    return centres


def _apply_filters(stmt, cities: list[str], categories: list[str], centres: list[Box] | None = None):
    if cities:
        stmt = stmt.where(func.lower(Place.city).in_([c.lower() for c in cities]))
    if centres:
        stmt = stmt.where(
            or_(
                *[
                    and_(
                        Place.latitude.between(lat - NEAR_LAT_DEG, lat + NEAR_LAT_DEG),
                        Place.longitude.between(lon - NEAR_LON_DEG, lon + NEAR_LON_DEG),
                    )
                    for lat, lon in centres
                ]
            )
        )
    if categories:
        stmt = stmt.where(func.lower(Place.category).in_([c.lower() for c in categories]))
    return stmt


def _search(
    db: Session,
    vector: list[float],
    cities: list[str],
    categories: list[str],
    limit: int,
    wants_best: bool,
    exclude_ids: set[int] | None = None,
    centres: list[Box] | None = None,
) -> list[tuple[Place, float]]:
    distance = Place.embedding.cosine_distance(vector).label("distance")
    stmt = select(Place, distance).where(Place.embedding.is_not(None))
    stmt = _apply_filters(stmt, cities, categories, centres)
    if exclude_ids:
        stmt = stmt.where(Place.id.not_in(exclude_ids))
    pool = max(limit, BEST_POOL) if wants_best else limit
    rows = db.execute(stmt.order_by(distance).limit(pool)).all()
    scored = [(place, 1.0 - float(dist)) for place, dist in rows]

    if wants_best:
        scored.sort(
            key=lambda pair: (
                W_SIM * pair[1]
                + W_RATE * ((pair[0].rate or 0.0) / 5.0)
                + W_SCORE * (pair[0].recommendation_score or 0.0)
            ),
            reverse=True,
        )
    return scored[:limit]


def _join(items: list[str]) -> str:
    return " / ".join(items)


def retrieve_relevant_places(
    db: Session,
    search_text: str,
    cities: list[str] | None = None,
    categories: list[str] | None = None,
    wants_best: bool = False,
    top_k: int = TOP_K,
    nearby: list[str] | None = None,
) -> RetrievalResult:
    cities = cities or []
    categories = categories or []
    nearby = nearby or []
    vector = embed_query(search_text)
    centres = _city_centres(db, nearby) if nearby else []

    exact = _search(db, vector, cities, categories, top_k, wants_best, centres=centres)
    results = list(exact)
    notice: str | None = None
    has_filters = bool(cities or categories or centres)
    where_names = cities + nearby  # a city filter and a "near" area both count as "location"

    if has_filters and len(results) < MIN_RESULTS:
        # relax in order: keep location / drop category, keep category / drop location, drop all
        # each stage: (cities, categories, centres, label)
        stages: list[tuple[list[str], list[str], list[Box], str]] = []
        if where_names and categories:
            stages.append((cities, [], centres, f"other places in or near {_join(where_names)}"))
            stages.append(([], categories, [], f"{_join(categories)} places elsewhere in Tunisia"))
        stages.append(([], [], [], "the closest matches across Tunisia"))

        asked = _join(categories + where_names) or "that"
        for stage_cities, stage_categories, stage_centres, label in stages:
            if len(results) >= top_k:
                break
            have = {p.id for p, _ in results}
            extra = _search(
                db, vector, stage_cities, stage_categories,
                top_k - len(results), wants_best, exclude_ids=have, centres=stage_centres,
            )
            if extra:
                results.extend(extra)
                if len(exact) == 0:
                    notice = f"I found no exact match for {asked}, so I'm showing {label}."
                else:
                    notice = (
                        f"I only found {len(exact)} exact match(es) for {asked}, "
                        f"so I added {label}."
                    )
            if len(results) >= MIN_RESULTS:
                break

    best_similarity = max((s for _, s in results), default=0.0)
    # final display order: rating desc, ties keep relevance order (sort is stable)
    ordered = sorted(results, key=lambda pair: pair[0].rate or 0.0, reverse=True)

    return RetrievalResult(
        places=[p for p, _ in ordered],
        similarities={p.id: s for p, s in results},
        best_similarity=best_similarity,
        filtered=has_filters and len(exact) > 0,
        notice=notice,
    )
