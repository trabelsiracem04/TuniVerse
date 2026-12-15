"""Hybrid retriever: SQL filters + pgvector cosine ranking.

See docs/RAG_Design_Decisions.md (sections 2, 3 and 7):
- filters are AND'd (cities OR'd among themselves, categories OR'd among themselves)
- no filters -> vector search over all places
- thin/empty result -> relax filters (drop category, then drop city, then none)
  and say so in a notice
- excluded cities/regions are never returned, even when filters are relaxed
- "best/top" questions blend similarity with rating and popularity
- "near X" questions blend similarity, rating and distance, with max 2 places per city
- the final top_k are sorted by rating (ties keep relevance order)
"""
from __future__ import annotations

import math
import re
from dataclasses import dataclass, field

from sqlalchemy import and_, func, not_, or_, select
from sqlalchemy.orm import Session

from app.models.place import Place
from app.rag.embeddings import embed_query

TOP_K = 5
MIN_RESULTS = 3          # below this, pad with relaxed-filter results
RANK_POOL = 300          # candidates considered when re-ranking ("best", "near")
# weights for "best/top" blending: similarity, rating, popularity score
W_SIM, W_RATE, W_SCORE = 0.4, 0.4, 0.2
# weights for "near X" blending: similarity, rating, closeness
NEAR_W_SIM, NEAR_W_RATE, NEAR_W_DIST = 0.35, 0.4, 0.25
MAX_PER_CITY_NEAR = 2

# The import script files everything it does not recognise under "monument", including
# cultural and trade centres. Chat searches skip them until the data itself is fixed.
# The pattern is used by both Python and Postgres, so keep to syntax they share.
NOT_A_MONUMENT = (
    r"cultural cent(er|re)|cent(er|re) culturel|complexe culturel|culture house"
    r"|maison de (la )?culture|trade cent(er|re)|cent(er|re) des arts"
    r"|centre le masque|globe statue"
)


@dataclass
class RetrievalResult:
    places: list[Place] = field(default_factory=list)      # sorted by rating, desc
    similarities: dict[int, float] = field(default_factory=dict)  # place id -> cosine similarity
    best_similarity: float = 0.0
    filtered: bool = False        # True if a location/category filter produced the exact results
    notice: str | None = None     # set when filters were relaxed


# "near X" = within 100 km of X. SQL pre-selects with a lat/lon box a little larger than that.
NEAR_KM = 100.0
NEAR_LAT_DEG = 0.92
NEAR_LON_DEG = 1.15

Centre = tuple[float, float]  # (latitude, longitude)


@dataclass
class _Filters:
    cities: list[str] = field(default_factory=list)
    categories: list[str] = field(default_factory=list)
    regions: list[str] = field(default_factory=list)
    centres: list[Centre] = field(default_factory=list)


@dataclass
class _Excluded:
    """Applied to every search, whatever else is relaxed."""

    cities: list[str] = field(default_factory=list)
    regions: list[str] = field(default_factory=list)
    skip_non_monuments: bool = True
    skip_hotels: bool = False


def _city_centres(db: Session, cities: list[str]) -> list[Centre]:
    """Centre of each city = average coordinates of its places."""
    centres: list[Centre] = []
    for city in cities:
        lat, lon = db.execute(
            select(func.avg(Place.latitude), func.avg(Place.longitude)).where(
                func.lower(Place.city) == city.lower()
            )
        ).one()
        if lat is not None and lon is not None:
            centres.append((float(lat), float(lon)))
    return centres


def distance_km(a: Centre, b: Centre) -> float:
    """Great-circle distance."""
    lat1, lon1, lat2, lon2 = map(math.radians, (*a, *b))
    h = (
        math.sin((lat2 - lat1) / 2) ** 2
        + math.cos(lat1) * math.cos(lat2) * math.sin((lon2 - lon1) / 2) ** 2
    )
    return 2 * 6371.0 * math.asin(math.sqrt(h))


def _lower(items: list[str]) -> list[str]:
    return [i.lower() for i in items]


def _apply_filters(stmt, filters: _Filters, excluded: _Excluded):
    if filters.cities:
        stmt = stmt.where(func.lower(Place.city).in_(_lower(filters.cities)))
    if filters.regions:
        stmt = stmt.where(func.lower(Place.region).in_(_lower(filters.regions)))
    if filters.centres:
        stmt = stmt.where(
            or_(
                *[
                    and_(
                        Place.latitude.between(lat - NEAR_LAT_DEG, lat + NEAR_LAT_DEG),
                        Place.longitude.between(lon - NEAR_LON_DEG, lon + NEAR_LON_DEG),
                    )
                    for lat, lon in filters.centres
                ]
            )
        )
    if filters.categories:
        stmt = stmt.where(func.lower(Place.category).in_(_lower(filters.categories)))
    if excluded.cities:
        stmt = stmt.where(func.lower(Place.city).not_in(_lower(excluded.cities)))
    if excluded.regions:
        stmt = stmt.where(func.lower(Place.region).not_in(_lower(excluded.regions)))
    if excluded.skip_hotels:
        stmt = stmt.where(func.lower(Place.category) != "accommodation")
    if excluded.skip_non_monuments:
        stmt = stmt.where(
            not_(
                and_(
                    func.lower(Place.category) == "monument",
                    Place.name.regexp_match(NOT_A_MONUMENT, flags="i"),
                )
            )
        )
    return stmt


def rank_best(scored: list[tuple[Place, float]]) -> list[tuple[Place, float]]:
    """Order for "best/top" questions: similarity, rating and popularity."""
    return sorted(
        scored,
        key=lambda pair: (
            W_SIM * pair[1]
            + W_RATE * ((pair[0].rate or 0.0) / 5.0)
            + W_SCORE * (pair[0].recommendation_score or 0.0)
        ),
        reverse=True,
    )


def rank_near(
    scored: list[tuple[Place, float]], centres: list[Centre], limit: int
) -> list[tuple[Place, float]]:
    """Order for "near X" questions: similarity, rating and closeness, max 2 per city."""
    candidates = []
    for place, sim in scored:
        km = min(distance_km((place.latitude, place.longitude), c) for c in centres)
        if km <= NEAR_KM:
            candidates.append((place, sim, km))
    if not candidates:
        return []

    # Similarities and ratings sit in narrow bands, so both are spread over 0..1 first;
    # otherwise distance would decide everything. `min_span` keeps tiny differences tiny.
    def spread(values: list[float], min_span: float) -> list[float]:
        low = min(values)
        span = max(max(values) - low, min_span)
        return [(v - low) / span for v in values]

    sims = spread([sim for _, sim, _ in candidates], min_span=0.2)
    rates = spread([place.rate or 0.0 for place, _, _ in candidates], min_span=0.5)
    scores = [
        NEAR_W_SIM * s + NEAR_W_RATE * r + NEAR_W_DIST * (1.0 - km / NEAR_KM)
        for s, r, (_, _, km) in zip(sims, rates, candidates)
    ]
    order = sorted(range(len(candidates)), key=lambda i: scores[i], reverse=True)

    picked: list[int] = []
    per_city: dict[str, int] = {}
    for i in order:
        city = candidates[i][0].city
        if per_city.get(city, 0) < MAX_PER_CITY_NEAR:
            per_city[city] = per_city.get(city, 0) + 1
            picked.append(i)
        if len(picked) == limit:
            break
    return [(candidates[i][0], candidates[i][1]) for i in picked]


def _search(
    db: Session,
    vector: list[float],
    filters: _Filters,
    excluded: _Excluded,
    limit: int,
    wants_best: bool,
    exclude_ids: set[int] | None = None,
) -> list[tuple[Place, float]]:
    distance = Place.embedding.cosine_distance(vector).label("distance")
    stmt = select(Place, distance).where(Place.embedding.is_not(None))
    stmt = _apply_filters(stmt, filters, excluded)
    if exclude_ids:
        stmt = stmt.where(Place.id.not_in(exclude_ids))
    pool = max(limit, RANK_POOL) if wants_best or filters.centres else limit
    rows = db.execute(stmt.order_by(distance).limit(pool)).all()
    scored = [(place, 1.0 - float(dist)) for place, dist in rows]

    if filters.centres:
        return rank_near(scored, filters.centres, limit)
    if wants_best:
        scored = rank_best(scored)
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
    regions: list[str] | None = None,
    excluded_cities: list[str] | None = None,
    excluded_regions: list[str] | None = None,
    exclude_ids: set[int] | None = None,
) -> RetrievalResult:
    cities = cities or []
    categories = categories or []
    nearby = nearby or []
    regions = regions or []
    exclude_ids = exclude_ids or set()     # places already shown ("another one")
    excluded = _Excluded(
        cities=excluded_cities or [],
        regions=excluded_regions or [],
        # someone asking about a cultural centre by name should still find it
        skip_non_monuments=not re.search(NOT_A_MONUMENT, search_text, re.IGNORECASE),
        # "a place in the south" is something to visit; well-rated hotels would win otherwise
        skip_hotels=bool(regions or nearby)
        and not categories
        and not re.search(r"\b(stay|sleep|overnight|spa)\b", search_text, re.IGNORECASE),
    )
    vector = embed_query(search_text)
    centres = _city_centres(db, nearby) if nearby else []
    min_results = min(MIN_RESULTS, top_k)

    asked_for = _Filters(cities, categories, regions, centres)
    exact = _search(db, vector, asked_for, excluded, top_k, wants_best, exclude_ids)
    results = list(exact)
    notice: str | None = None
    has_filters = bool(cities or categories or centres or regions)
    # a city, a region and a "near" area all count as "location"
    where_names = cities + nearby + regions

    if has_filters and len(results) < min_results:
        # relax in order: keep location / drop category, keep category / drop location, drop all
        stages: list[tuple[_Filters, str]] = []
        if where_names and categories:
            stages.append((
                _Filters(cities, [], regions, centres),
                f"other places in or near {_join(where_names)}",
            ))
            stages.append((
                _Filters(categories=categories),
                f"{_join(categories)} places elsewhere in Tunisia",
            ))
        stages.append((_Filters(), "the closest matches across Tunisia"))

        asked = _join(categories + where_names) or "that"
        for stage_filters, label in stages:
            if len(results) >= top_k:
                break
            have = exclude_ids | {p.id for p, _ in results}
            extra = _search(
                db, vector, stage_filters, excluded,
                top_k - len(results), wants_best, exclude_ids=have,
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
            if len(results) >= min_results:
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
