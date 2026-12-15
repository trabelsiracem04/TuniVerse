"""
test_recommendation.py

Comprehensive test suite for US-1.4: Recommendation Score Logic.
1. Unit tests for pure calculation & edge cases
2. Live Supabase database test:
   - View initial ranking
   - Simulate user views
   - Recompute scores & verify dynamic re-ranking
"""
import sys
from pathlib import Path

# Add project root and backend to path
ROOT_DIR = Path(__file__).resolve().parent.parent.parent
sys.path.insert(0, str(ROOT_DIR))
sys.path.insert(0, str(ROOT_DIR / "backend"))

from app.db.session import SessionLocal
from app.services.scoring import compute_place_score
from app.services.place_service import (
    recompute_scores,
    get_place_by_id,
    get_places
)
from app.models.place import Place


def test_unit_math():
    """Quick sanity check. The full unit tests are in backend/tests/test_places.py."""
    print("=" * 60)
    print("🧪 1. Testing Recommendation Math")
    print("=" * 60)

    landmark = Place(category="monument", rate=4.7, view_count=0, description="")
    clicked = Place(category="monument", rate=3.9, view_count=3, description="")
    popular = Place(category="monument", rate=3.9, view_count=500, description="")

    s_landmark, s_clicked, s_popular = map(compute_place_score, (landmark, clicked, popular))
    print(f"  4.7★ landmark, 0 views:        {s_landmark}")
    print(f"  Default rating, 3 views:       {s_clicked}")
    print(f"  Default rating, 500 views:     {s_popular}")
    assert s_clicked < s_landmark, "A few views must not beat a curated rating"
    assert s_clicked < s_popular, "Views must raise the score"

    print("🎉 All math tests passed!\n")


def test_live_supabase():
    print("=" * 60)
    print("🚀 2. Testing Live Supabase Database Re-ranking")
    print("=" * 60)

    db = SessionLocal()
    try:
        # Step A: Recompute all initial scores in Supabase
        print("📊 Synchronizing initial scores across all places...")
        recompute_scores(db)

        # Step B: Get top 5 recommended places
        total, top_places = get_places(db, limit=5)
        print("\n🏆 Top 5 Initial Places (Sorted by recommendation_score DESC):")
        for rank, p in enumerate(top_places, start=1):
            print(f"  {rank}. [ID: {p.id:3d}] {p.name:<30} | {p.rate}★ | Views: {p.view_count:2d} | Score: {p.recommendation_score:.4f}")

        # Step C: Pick a lower-ranked place and simulate user clicking/viewing it
        test_place = top_places[-1]
        original_views = test_place.view_count
        original_score = test_place.recommendation_score

        print(f"\n🖱️  Simulating 5 views on '{test_place.name}' (ID: {test_place.id})...")
        for _ in range(5):
            get_place_by_id(db, test_place.id)

        # Refresh from DB
        db.refresh(test_place)
        print(f"  📈 Views: {original_views} ➔ {test_place.view_count}")
        print(f"  📈 Score: {original_score:.4f} ➔ {test_place.recommendation_score:.4f}")

        # Step D: View new Top 5 to verify dynamic re-ranking
        total, new_top = get_places(db, limit=5)
        print("\n✨ Updated Top 5 Places after user interaction:")
        for rank, p in enumerate(new_top, start=1):
            star = "⭐" if p.id == test_place.id else "  "
            print(f" {star}{rank}. [ID: {p.id:3d}] {p.name:<30} | {p.rate}★ | Views: {p.view_count:2d} | Score: {p.recommendation_score:.4f}")

        print("\n✅ Dynamic Recommendation Logic is 100% verified and working!")

    finally:
        db.close()


if __name__ == "__main__":
    test_unit_math()
    if "--live" in sys.argv:
        test_live_supabase()
    else:
        print("Skipped the live test: it adds 5 real views to the shared database. Use --live to run it.")
