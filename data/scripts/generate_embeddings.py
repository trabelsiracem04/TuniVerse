"""Embed all places and store the vectors in places.embedding.

Usage (from the repo root, with the project venv):
    .venv\\Scripts\\python.exe data\\scripts\\generate_embeddings.py            # only rows with no embedding
    .venv\\Scripts\\python.exe data\\scripts\\generate_embeddings.py --force    # re-embed everything
    .venv\\Scripts\\python.exe data\\scripts\\generate_embeddings.py --dry-run  # print sample texts, no DB writes
"""
import argparse
import sys
import time
from pathlib import Path

BACKEND_DIR = Path(__file__).resolve().parents[2] / "backend"
sys.path.insert(0, str(BACKEND_DIR))

from sqlalchemy import select, func  # noqa: E402

from app.db.session import SessionLocal  # noqa: E402
from app.models.place import Place  # noqa: E402
from app.rag.embeddings import build_place_text, embed_documents  # noqa: E402


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--force", action="store_true", help="re-embed all places")
    parser.add_argument("--dry-run", action="store_true", help="print sample texts and exit")
    parser.add_argument("--batch-size", type=int, default=64)
    args = parser.parse_args()

    db = SessionLocal()
    try:
        query = select(Place.id)
        if not args.force:
            query = query.where(Place.embedding.is_(None))
        ids = [row[0] for row in db.execute(query.order_by(Place.id)).all()]
        total = len(ids)
        print(f"Places to embed: {total}")

        if args.dry_run:
            for place in db.query(Place).filter(Place.id.in_(ids[:5])).order_by(Place.id):
                print("-" * 60)
                print(build_place_text(place))
            return

        done = 0
        started = time.time()
        for start in range(0, total, args.batch_size):
            chunk_ids = ids[start : start + args.batch_size]
            places = db.query(Place).filter(Place.id.in_(chunk_ids)).order_by(Place.id).all()
            vectors = embed_documents([build_place_text(p) for p in places])

            for place, vec in zip(places, vectors):
                place.embedding = vec

            # simple retry: transient network errors on Supabase should not lose the run
            for attempt in range(3):
                try:
                    db.commit()
                    break
                except Exception as exc:  # noqa: BLE001
                    db.rollback()
                    if attempt == 2:
                        raise
                    wait = 2 ** attempt
                    print(f"commit failed ({exc.__class__.__name__}), retrying in {wait}s")
                    time.sleep(wait)
                    for place, vec in zip(places, vectors):
                        place.embedding = vec

            done += len(places)
            print(f"  {done}/{total} embedded ({time.time() - started:.0f}s)")

        embedded = db.execute(select(func.count()).select_from(Place).where(Place.embedding.is_not(None))).scalar()
        print(f"Done. Places with an embedding: {embedded}")
    finally:
        db.close()


if __name__ == "__main__":
    main()
