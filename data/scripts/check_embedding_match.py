"""READ-ONLY check: does a remote embedding backend give the same bge vectors?

Compares the place vectors stored in Supabase (made with sentence-transformers)
with fresh vectors from the chosen backend for the same texts, compares query
vectors from both backends, checks that the top-5 search results agree, and
prints timings. It only runs SELECTs, inside a READ ONLY transaction.

Usage (from the repo root, with the backend venv and the CLOUDFLARE_* variables
set in backend/.env):
    backend\\.venv\\Scripts\\python.exe data\\scripts\\check_embedding_match.py
    backend\\.venv\\Scripts\\python.exe data\\scripts\\check_embedding_match.py --sample 100
    backend\\.venv\\Scripts\\python.exe data\\scripts\\check_embedding_match.py --backend cloudflare
"""
import argparse
import sys
import time
from pathlib import Path

BACKEND_DIR = Path(__file__).resolve().parents[2] / "backend"
sys.path.insert(0, str(BACKEND_DIR))

import numpy as np  # noqa: E402
from sqlalchemy import select, text  # noqa: E402

from app.core.config import settings  # noqa: E402
from app.db.session import SessionLocal  # noqa: E402
from app.models.place import Place  # noqa: E402
from app.rag import embeddings as emb  # noqa: E402

QUESTIONS = [
    "best beaches near Hammamet",
    "cheap hotel in Tunis medina",
    "Roman ruins and archaeological sites",
    "family friendly activities in Sousse",
    "desert tours from Tozeur",
]


def use_backend(name: str) -> None:
    settings.EMBEDDING_BACKEND = name


def top_ids(db, vector, k=5) -> list[int]:
    dist = Place.embedding.cosine_distance(vector)
    stmt = select(Place.id).where(Place.embedding.is_not(None)).order_by(dist).limit(k)
    return [r[0] for r in db.execute(stmt).all()]


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--sample", type=int, default=50)
    parser.add_argument("--backend", default="cloudflare", help="backend to compare with the stored vectors")
    args = parser.parse_args()
    name = args.backend

    db = SessionLocal()
    try:
        db.execute(text("SET TRANSACTION READ ONLY"))
        places = (
            db.query(Place)
            .filter(Place.embedding.is_not(None))
            .order_by(Place.id)
            .limit(args.sample)
            .all()
        )
        stored = np.array([np.asarray(p.embedding, dtype=np.float32) for p in places])
        texts = [emb.build_place_text(p) for p in places]
        print(f"Places compared: {len(places)}")

        use_backend(name)
        start = time.perf_counter()
        remote_docs = np.array(emb.embed_documents(texts))
        print(f"Time: {time.perf_counter() - start:.2f} s for {len(texts)} places with {name}")

        doc_cos = np.sum(stored * remote_docs, axis=1)
        print(
            f"Place vectors, stored vs {name} cosine: "
            f"min {doc_cos.min():.4f}  mean {doc_cos.mean():.4f}"
        )

        remote_q, times = [], []
        for q in QUESTIONS:
            start = time.perf_counter()
            remote_q.append(emb.embed_query(q))
            times.append(time.perf_counter() - start)
        print(f"Time per question with {name}: " + ", ".join(f"{t:.2f} s" for t in times))
        try:
            use_backend("local")
            local_q = [emb.embed_query(q) for q in QUESTIONS]
        except ImportError:
            local_q = None
            print("sentence-transformers not installed: skipping query comparison")

        if local_q is not None:
            q_cos = [float(np.dot(a, b)) for a, b in zip(local_q, remote_q)]
            print(f"Query vectors, local vs {name} cosine: min {min(q_cos):.4f}")
            print(f"Top-5 search results (stored place vectors), local vs {name} query:")
            for q, lq, rq in zip(QUESTIONS, local_q, remote_q):
                a, b = top_ids(db, lq), top_ids(db, rq)
                print(f"  {len(set(a) & set(b))}/5 same  {'same order' if a == b else ''}  - {q}")

        print()
        if doc_cos.min() >= 0.99:
            print("RESULT: vectors match closely. No re-embedding needed.")
        else:
            print("RESULT: vectors drift. Re-embedding would be needed (not done by this script).")
    finally:
        db.rollback()
        db.close()


if __name__ == "__main__":
    main()
