import sqlalchemy
from typing import Optional, Tuple, List
from sqlalchemy.orm import Session, defer
from sqlalchemy import func
from app.models.place import Place
from app.services.scoring import compute_place_score

# Detail-only columns that place cards do not use.
CARD_DEFERRED = (defer(Place.description), defer(Place.images))


# =============================================================================
# 🎯 RECOMMENDATION SCORES (formula in app/services/scoring.py)
# =============================================================================

def recompute_scores(db: Session) -> None:
    """
    Rescore every place. Needed after seeding, or after changing the formula or the
    place data; a single view only rescores the viewed place (see get_place_by_id).
    """
    rows = db.query(
        Place.id,
        Place.category,
        Place.rate,
        Place.view_count,
        Place.description,
        Place.cover_image,
    ).all()

    # One UPDATE for all rows: a round trip per place would be slow on Supabase.
    db.execute(
        sqlalchemy.text("""
            UPDATE places
            SET recommendation_score = scored.score
            FROM unnest(
                CAST(:ids AS integer[]), CAST(:scores AS double precision[])
            ) AS scored(id, score)
            WHERE places.id = scored.id
        """),
        {
            "ids": [row.id for row in rows],
            "scores": [compute_place_score(row) for row in rows],
        },
    )
    db.commit()


# =============================================================================
# 🔍 CORE RETRIEVAL & FILTERING QUERIES
# =============================================================================

def get_places(
    db: Session,
    category: Optional[str] = None,
    sub_category: Optional[str] = None,
    city: Optional[str] = None,
    search: Optional[str] = None,
    limit: int = 100,
    offset: int = 0,
) -> Tuple[int, List[Place]]:
    """
    List places filtered by category, sub_category, city, or search term.
    Results are ordered by recommendation_score DESC, then rate DESC, then id
    (the id keeps pagination stable when scores are equal).
    """
    query = db.query(Place)

    if category:
        query = query.filter(func.lower(Place.category) == category.strip().lower())
    if sub_category:
        query = query.filter(func.lower(Place.sub_category) == sub_category.strip().lower())
    if city:
        query = query.filter(func.lower(Place.city) == city.strip().lower())
    if search:
        search_pattern = f"%{search.strip().lower()}%"
        query = query.filter(
            (func.lower(Place.name).like(search_pattern))
            | (func.lower(Place.short_desc).like(search_pattern))
            | (func.lower(Place.city).like(search_pattern))
        )

    total = query.count()

    places = (
        query.options(*CARD_DEFERRED)
        .order_by(Place.recommendation_score.desc(), Place.rate.desc(), Place.id)
        .offset(offset)
        .limit(limit)
        .all()
    )

    return total, places


def get_place_by_id(db: Session, place_id: int) -> Optional[Place]:
    """
    Fetch a place by ID, count the view, and update that place's score.
    """
    place = db.query(Place).filter(Place.id == place_id).first()
    if not place:
        return None

    # Increment in SQL so simultaneous views are all counted
    place.view_count = Place.view_count + 1
    db.flush()
    db.refresh(place)

    place.recommendation_score = compute_place_score(place)
    db.commit()
    db.refresh(place)
    return place


def get_filter_options(db: Session) -> dict:
    """
    Return distinct categories, sub-categories, and cities to populate frontend filter dropdowns.
    """
    cities = [r[0] for r in db.query(Place.city).distinct().order_by(Place.city).all() if r[0]]
    categories = [r[0] for r in db.query(Place.category).distinct().order_by(Place.category).all() if r[0]]
    sub_categories = [r[0] for r in db.query(Place.sub_category).distinct().order_by(Place.sub_category).all() if r[0]]
    return {
        "cities": cities,
        "categories": categories,
        "sub_categories": sub_categories,
    }


def get_place_names(db: Session) -> List[Tuple[int, str, str]]:
    """(id, name, city) of every place: lets the chatbot recognise place names in a chat."""
    return [tuple(row) for row in db.query(Place.id, Place.name, Place.city).all()]


def get_similar_places(db: Session, place_id: int, limit: int = 4) -> List[Place]:
    """
    Returns up to `limit` places that share the same category or city as the given place,
    excluding the place itself, ordered by recommendation_score DESC.
    """
    place = db.query(Place).filter(Place.id == place_id).first()
    if not place:
        return []

    return (
        db.query(Place)
        .options(*CARD_DEFERRED)
        .filter(Place.id != place_id)
        .filter(
            (func.lower(Place.category) == place.category.lower())
            | (func.lower(Place.city) == place.city.lower())
        )
        .order_by(Place.recommendation_score.desc())
        .limit(limit)
        .all()
    )
