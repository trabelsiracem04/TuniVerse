"""Unit tests for the place score. No database needed."""
from types import SimpleNamespace

import pytest

from app.services.scoring import (
    compute_place_score,
    content_score,
    popularity_score,
    quality_score,
)

PHOTO = "https://upload.wikimedia.org/wikipedia/commons/x.jpg"
STOCK = "https://images.unsplash.com/photo-1544644181-1484b3fdfc62?w=800"
TEMPLATE = (
    "X is an interesting roman monument located in Beja, North West, Tunisia, "
    "worth discovering during regional travel."
)


def make_place(**overrides):
    values = dict(
        category="monument", rate=3.9, view_count=0, description=TEMPLATE, cover_image=None
    )
    return SimpleNamespace(**{**values, **overrides})


def test_score_stays_between_0_and_1():
    best = make_place(rate=5.0, view_count=10**9, description="x" * 500, cover_image=PHOTO)
    worst = make_place(category="accommodation", rate=0.5)
    assert 0.99 < compute_place_score(best) <= 1.0
    assert compute_place_score(worst) == 0.0


def test_known_value():
    # Dougga: 0.60 * (4.7 - 3) / 2 + 0.25 * 0 + 0.15 * 1
    dougga = make_place(rate=4.7, description="x" * 200, cover_image=PHOTO)
    assert compute_place_score(dougga) == 0.66


def test_more_views_never_lower_the_score():
    scores = [compute_place_score(make_place(view_count=v)) for v in (0, 1, 5, 20, 100, 5000)]
    assert scores == sorted(scores)
    assert scores[0] < scores[-1]
    assert popularity_score(20) == 0.5


def test_a_few_views_do_not_beat_a_curated_rating():
    clicked = make_place(view_count=3)
    landmark = make_place(rate=4.7)
    assert compute_place_score(clicked) < compute_place_score(landmark)


@pytest.mark.parametrize(
    "category, rate",
    [("museum", 4.2), ("monument", 4.1), ("monument", 3.9), ("beach", 4.3),
     ("nature", 4.2), ("cultural", 4.0), ("monument", 0.0), ("monument", None)],
)
def test_default_or_missing_rating_is_neutral(category, rate):
    assert quality_score(category, rate) == pytest.approx(0.4)


def test_hotel_rating_counts_half():
    neutral = quality_score("accommodation", 3.8)
    hotel_gain = quality_score("accommodation", 4.6) - neutral
    monument_gain = quality_score("monument", 4.6) - neutral
    assert hotel_gain == pytest.approx(monument_gain / 2)


def test_content_points():
    assert content_score(TEMPLATE, None) == 0
    assert content_score(TEMPLATE, STOCK) == 0
    assert content_score(TEMPLATE, PHOTO) == 0.5
    assert content_score("x" * 100, None) == 0.25
    assert content_score("x" * 200, PHOTO) == 1.0


def test_empty_fields_do_not_crash():
    empty = make_place(
        category=None, rate=None, view_count=None, description=None, cover_image=None
    )
    assert compute_place_score(empty) == pytest.approx(0.24)
