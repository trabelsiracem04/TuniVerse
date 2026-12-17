"""Hybrid retriever: SQL filters + (pgvector cosine search, merged by RRF with name search).

See docs/RAG_Design_Decisions.md (sections 2, 3 and 7):
- filters are AND'd (cities OR'd among themselves, categories OR'd among themselves)
- no filters -> vector search over all places
- thin/empty result -> relax filters (drop category, then drop city, then none)
  and say so in a notice
- excluded cities/regions are never returned, even when filters are relaxed
- "best/top" questions blend similarity with rating and popularity
- "near X" questions blend similarity, rating and distance, with max 2 places per city
- the final top_k are sorted by rating (ties keep relevance order)
- inside the filtered set, a typo/accent-tolerant search on place names (pg_trgm over
  f_unaccent(lower(name)), see migration b7e1f4a2c9d0) runs next to the vector search,
  and the two rankings are merged with Reciprocal Rank Fusion. A strong name match also
  counts as relevant for the "no info" guardrail.
"""
from __future__ import annotations

import math
import re
from dataclasses import dataclass, field

from sqlalchemy import and_, func, literal, not_, or_, select
from sqlalchemy.exc import DBAPIError
from sqlalchemy.orm import Session

from app.models.place import Place
from app.rag.embeddings import embed_query
from app.rag.query_parser import normalize

TOP_K = 5
MIN_RESULTS = 3          # below this, pad with relaxed-filter results
RANK_POOL = 300          # candidates considered when re-ranking ("best", "near")
# weights for "best/top" blending: similarity, rating, popularity score
W_SIM, W_RATE, W_SCORE = 0.4, 0.4, 0.2
# weights for "near X" blending: similarity, rating, closeness
NEAR_W_SIM, NEAR_W_RATE, NEAR_W_DIST = 0.35, 0.4, 0.25
MAX_PER_CITY_NEAR = 2

# --- name search + Reciprocal Rank Fusion -----------------------------------
RRF_K = 60                 # standard RRF constant: score = sum of 1 / (RRF_K + rank)
VECTOR_POOL = 30           # vector candidates merged with name matches (plain questions)
KEYWORD_POOL = 30          # name-search candidates
KEYWORD_MIN = 0.6          # word similarity needed to be a name-search candidate
STRONG_NAME_MATCH = 0.7    # from here a name match counts as relevant on its own
MAX_KEYWORD_WORDS = 6

# Words that say nothing about which place is meant. Category and filler words are left
# out too: every "... Beach" would match "beaches", and the category filter covers that.
KEYWORD_STOPWORDS = {
    "a", "an", "the", "and", "or", "of", "in", "on", "at", "to", "for", "from", "with",
    "near", "around", "by", "about", "is", "are", "was", "be", "it", "its", "this", "that",
    "what", "which", "where", "when", "who", "how", "why", "can", "could", "should", "would",
    "do", "does", "i", "me", "my", "we", "us", "you", "your", "please", "tell", "show",
    "give", "find", "know", "want", "like", "visit", "see", "go", "get", "some", "any",
    "more", "other", "others", "another", "one", "ones", "best", "top", "good", "great",
    "nice", "cheap", "cheaper", "cheapest", "expensive", "free", "there", "here", "also",
    "not", "no", "yes", "hi", "hello", "thanks", "le", "la", "les", "de", "du", "des",
    "et", "en", "un", "une", "au", "aux", "place", "places", "spot", "spots", "thing",
    "things", "tunisia", "tunisian", "tunisie", "city", "town", "area", "region", "south",
    "north", "east", "west", "beach", "beaches", "plage", "plages", "museum", "museums",
    "musee", "hotel", "hotels", "restaurant", "restaurants", "monument", "monuments",
    "site", "sites", "park", "parks", "nature", "culture", "cultural", "historical",
    "history", "accommodation", "stay", "sleep", "eat", "food", "trip", "day", "days",
    "open", "opening", "hours", "time", "times", "price", "prices", "ticket", "tickets",
    "cost", "costs", "entry", "fee", "fees", "much", "many", "far", "worth", "quiet",
    "family", "kids", "romantic", "beautiful", "famous", "popular", "old", "new", "big",
}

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
    # place id -> relevance: cosine similarity, or the name score for a strong name match
    similarities: dict[int, float] = field(default_factory=dict)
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


def keyword_terms(search_text: str, already_filtered: list[str] | tuple = ()) -> str:
    """The words of a question that could name a place ("" when there are none).

    `already_filtered` are the cities, regions and categories the SQL filters already
    apply: their words would only match every place in the filtered set.
    """
    skip = set(KEYWORD_STOPWORDS)
    for name in already_filtered:
        skip.update(normalize(name).split())
    words = [
        w for w in normalize(search_text).split()
        if len(w) > 1 and not w.isdigit() and w not in skip
    ]
    return " ".join(list(dict.fromkeys(words))[:MAX_KEYWORD_WORDS])


def _name_score(terms: str):
    """SQL: how well the question's words appear in the (accent-free) place name, 0..1.

    For several words: the mean of the whole phrase's score and the average word score,
    so "sidi bou sayed" ranks "Sidi Bou Saïd" well above "Sidi Mahrez", which only
    shares one word.
    """
    name = func.f_unaccent(func.lower(Place.name))
    whole = func.word_similarity(literal(terms), name)
    words = terms.split()
    if len(words) == 1:
        return whole
    per_word = [func.word_similarity(literal(w), name) for w in words]
    word_sum = per_word[0]
    for score in per_word[1:]:
        word_sum = word_sum + score
    return (whole + word_sum / len(words)) / 2


def build_keyword_query(
    vector: list[float],
    terms: str,
    filters: _Filters,
    excluded: _Excluded,
    exclude_ids: set[int] | None,
    limit: int = KEYWORD_POOL,
):
    """Name search inside the same filters as the vector search."""
    score = _name_score(terms).label("name_score")
    distance = Place.embedding.cosine_distance(vector).label("distance")
    stmt = select(Place, distance, score).where(Place.embedding.is_not(None))
    stmt = _apply_filters(stmt, filters, excluded)
    if exclude_ids:
        stmt = stmt.where(Place.id.not_in(exclude_ids))
    return stmt.where(score >= KEYWORD_MIN).order_by(score.desc(), Place.id).limit(limit)


def _keyword_search(
    db: Session, vector, terms, filters, excluded, exclude_ids
) -> list[tuple[Place, float, float]]:
    """(place, cosine similarity, name score), best name match first."""
    if not terms:
        return []
    stmt = build_keyword_query(vector, terms, filters, excluded, exclude_ids)
    try:
        # a savepoint, so a database without the name-search migration only loses this part
        with db.begin_nested():
            rows = db.execute(stmt).all()
    except DBAPIError as exc:
        print(f"[rag] name search unavailable, vector only: {exc.__class__.__name__}")
        return []
    return [(place, 1.0 - float(dist), float(score)) for place, dist, score in rows]


def rrf_merge(
    vector_hits: list[tuple[Place, float]],
    name_hits: list[tuple[Place, float, float]],
) -> list[tuple[Place, float]]:
    """Reciprocal Rank Fusion of the two rankings.

    Returns (place, relevance), best first. Relevance is the cosine similarity, raised to
    the name score for strong name matches, so "best"/"near" re-ranking and the guardrail
    treat a place the user named as relevant even when its description is not similar.
    """
    fused: dict[int, float] = {}
    places: dict[int, Place] = {}
    relevance: dict[int, float] = {}
    for rank, (place, sim) in enumerate(vector_hits, 1):
        fused[place.id] = fused.get(place.id, 0.0) + 1.0 / (RRF_K + rank)
        places[place.id] = place
        relevance[place.id] = sim
    for rank, (place, sim, name_score) in enumerate(name_hits, 1):
        fused[place.id] = fused.get(place.id, 0.0) + 1.0 / (RRF_K + rank)
        places[place.id] = place
        boosted = name_score if name_score >= STRONG_NAME_MATCH else 0.0
        relevance[place.id] = max(relevance.get(place.id, sim), sim, boosted)
    # sorted() is stable: equal scores keep the vector order, then the name order
    order = sorted(fused, key=lambda pid: fused[pid], reverse=True)
    return [(places[pid], relevance[pid]) for pid in order]


def _search(
    db: Session,
    vector: list[float],
    filters: _Filters,
    excluded: _Excluded,
    limit: int,
    wants_best: bool,
    exclude_ids: set[int] | None = None,
    terms: str = "",
) -> list[tuple[Place, float]]:
    distance = Place.embedding.cosine_distance(vector).label("distance")
    stmt = select(Place, distance).where(Place.embedding.is_not(None))
    stmt = _apply_filters(stmt, filters, excluded)
    if exclude_ids:
        stmt = stmt.where(Place.id.not_in(exclude_ids))
    if wants_best or filters.centres:
        pool = max(limit, RANK_POOL)
    else:
        pool = max(limit, VECTOR_POOL) if terms else limit
    rows = db.execute(stmt.order_by(distance).limit(pool)).all()
    scored = [(place, 1.0 - float(dist)) for place, dist in rows]

    name_hits = _keyword_search(db, vector, terms, filters, excluded, exclude_ids)
    if name_hits:
        scored = rrf_merge(scored, name_hits)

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
    terms = keyword_terms(search_text, cities + nearby + regions + categories)
    centres = _city_centres(db, nearby) if nearby else []
    min_results = min(MIN_RESULTS, top_k)

    asked_for = _Filters(cities, categories, regions, centres)
    exact = _search(db, vector, asked_for, excluded, top_k, wants_best, exclude_ids, terms)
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
                top_k - len(results), wants_best, exclude_ids=have, terms=terms,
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
