"""Place recommendation score (US-1.4).

score = 0.60 * quality + 0.25 * popularity + 0.15 * content      (0.0 to 1.0)

The score depends only on the place itself, so one view rescores one row.
This is the only copy of the formula.
"""
from __future__ import annotations

W_QUALITY, W_POPULARITY, W_CONTENT = 0.60, 0.25, 0.15

# Quality: ratings are compared on a 3-to-5 scale, because almost all fall there.
MIN_RATE, MAX_RATE = 3.0, 5.0
# What we assume about a place whose rating tells us nothing.
NEUTRAL_RATE = 3.8
# Hotel ratings come from another source than attraction ratings: count them half.
HOTEL_CATEGORY = "accommodation"
HOTEL_CONFIDENCE = 0.5

# Ratings given to every place of a category when no real one was known.
# Keep in sync with get_rate_and_score() in data/scripts/format_places_dataset.py.
DEFAULT_RATES: dict[str, tuple[float, ...]] = {
    "museum": (4.2,),
    "monument": (4.1, 3.9),
    "beach": (4.3,),
    "nature": (4.2,),
    "cultural": (4.0,),
}

# Number of views that earns half of the popularity points.
POPULARITY_K = 20

# Content: a real photo and a real description, half each.
FULL_DESCRIPTION_LENGTH = 200
TEMPLATE_DESCRIPTION = "worth discovering during regional travel"
STOCK_IMAGE_HOST = "images.unsplash.com"


def rating_confidence(category: str | None, rate: float | None) -> float:
    """How much the stored rating can be trusted (0 = not at all, 1 = fully)."""
    if not rate or rate <= 0:
        return 0.0
    category = (category or "").lower()
    if category == HOTEL_CATEGORY:
        return HOTEL_CONFIDENCE
    if any(abs(rate - default) < 0.001 for default in DEFAULT_RATES.get(category, ())):
        return 0.0
    return 1.0


def quality_score(category: str | None, rate: float | None) -> float:
    confidence = rating_confidence(category, rate)
    effective_rate = NEUTRAL_RATE + confidence * ((rate or 0.0) - NEUTRAL_RATE)
    return max(0.0, min(1.0, (effective_rate - MIN_RATE) / (MAX_RATE - MIN_RATE)))


def popularity_score(view_count: int | None) -> float:
    views = max(0, view_count or 0)
    return views / (views + POPULARITY_K)


def content_score(description: str | None, cover_image: str | None) -> float:
    has_photo = bool(cover_image) and STOCK_IMAGE_HOST not in cover_image
    text = (description or "").strip()
    if TEMPLATE_DESCRIPTION in text:
        text = ""
    return 0.5 * has_photo + 0.5 * min(1.0, len(text) / FULL_DESCRIPTION_LENGTH)


def compute_place_score(place) -> float:
    """Score a Place, or any object with the same attributes."""
    score = (
        W_QUALITY * quality_score(place.category, place.rate)
        + W_POPULARITY * popularity_score(place.view_count)
        + W_CONTENT * content_score(place.description, place.cover_image)
    )
    return round(score, 4)
