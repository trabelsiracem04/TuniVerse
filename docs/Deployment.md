# Deploying TuniVerse (free): Vercel + Render + Supabase

| Part | Host | Plan |
|---|---|---|
| Frontend (`frontend/`, Vite + React) | Vercel | Hobby (free) |
| Backend (`backend/`, FastAPI) | Render | Free web service (512 MB, sleeps after 15 min idle, ~1 min to wake) |
| Database (Postgres + pgvector) | Supabase | Free (pauses after ~1 week without activity) |
| Chat answers | Gemini API | Free tier |
| Embeddings (`BAAI/bge-base-en-v1.5`) | Cloudflare Workers AI (`@cf/baai/bge-base-en-v1.5`, CLS pooling) | Free (10,000 neurons/day ≈ 1.6M tokens) |

Flow: browser → Vercel (static React app) → `VITE_API_URL` on Render → Supabase + Cloudflare (question embedding) + Gemini. Chat answers stream back as Server-Sent Events.

## How the code supports both local and production

- `frontend/src/config/api.ts`: `API_BASE_URL = VITE_API_URL || "/api/v1"`. Unset locally, so the Vite proxy still works.
- `frontend/vercel.json`: sends every path to `index.html`, so `/chat` and `/place/12` work on refresh.
- `backend/app/core/config.py`: `CORS_ORIGINS` (comma-separated), `CORS_ORIGIN_REGEX`, `EMBEDDING_BACKEND` (`local` by default, `cloudflare` on Render), `CLOUDFLARE_ACCOUNT_ID`, `CLOUDFLARE_API_TOKEN`, `EMBEDDING_TIMEOUT`.
- `backend/requirements.txt`: local development (unchanged, includes sentence-transformers/torch).
- `backend/requirements-render.txt`: production only, no torch, no model (embeddings come from Cloudflare).
- `render.yaml`: Render Blueprint (root dir, build/start commands, health check, Python 3.12, env vars).

## 1. Check the embeddings first (on your PC, read-only)

Put `CLOUDFLARE_ACCOUNT_ID` and `CLOUDFLARE_API_TOKEN` (Cloudflare dashboard: Account ID, and an API token made with the
"Workers AI" template) in `backend/.env`, then run (nothing to install):

```powershell
backend\.venv\Scripts\python.exe data\scripts\check_embedding_match.py
```

If it prints `No re-embedding needed`, go on. If it says the vectors drift, re-embed once with Cloudflare
(this WRITES to Supabase and replaces every place vector; to undo, run the same command with `EMBEDDING_BACKEND=local`):

```powershell
$env:EMBEDDING_BACKEND="cloudflare"; backend\.venv\Scripts\python.exe data\scripts\generate_embeddings.py --force; Remove-Item Env:EMBEDDING_BACKEND
```

## 2. Render (backend)

1. render.com → sign in with GitHub → **New → Blueprint** → pick the TuniVerse repo (it reads `render.yaml`).
   Or **New → Web Service** with: Root Directory `backend`, Runtime Python,
   Build `pip install -r requirements-render.txt`,
   Start `uvicorn app.main:app --host 0.0.0.0 --port $PORT`, Instance **Free**, Health check `/health`.
2. Environment variables:
   - `DATABASE_URL` = Supabase pooler URL (port 6543)
   - `GEMINI_API_KEY`
   - `CLOUDFLARE_ACCOUNT_ID`, `CLOUDFLARE_API_TOKEN` (same values as in `backend/.env`)
   - `SECRET_KEY` (any long random string)
   - `CORS_ORIGINS` = your Vercel URL, e.g. `https://tuniverse.vercel.app` (fill after step 3, then redeploy)
   - `CORS_ORIGIN_REGEX` = optional, e.g. `^https://tuniverse(-[a-z0-9-]+)?\.vercel\.app$` for preview URLs
   - `PYTHON_VERSION=3.12.8`, `ENVIRONMENT=production`, `EMBEDDING_BACKEND=cloudflare`, `EMBEDDING_TIMEOUT=15`,
     `EMBEDDING_MODEL=BAAI/bge-base-en-v1.5`, `EMBEDDING_DIM=768`, `LLM_MODEL`, `LLM_FALLBACK_MODEL`, `WEAK_MATCH_CUTOFF`
3. Deploy, then open `https://<service>.onrender.com/health` and `/docs`.

## 3. Vercel (frontend)

1. vercel.com → **Add New → Project** → import the repo.
2. Root Directory `frontend`, Framework **Vite** (build `npm run build`, output `dist`).
3. Environment variable `VITE_API_URL=https://<service>.onrender.com/api/v1` (read at build time: redeploy after changing it).
4. Deploy, then put the Vercel URL in Render's `CORS_ORIGINS`.

## 4. Smoke test

Explore page loads places, open a place, refresh on `/place/<id>` and `/chat`, ask the chat a question and watch it stream.
The first request after 15 minutes idle waits ~1 minute while Render wakes up.

## Notes

- Cloudflare free quota resets daily at 00:00 UTC; over it, embedding calls fail (chat shows an error, browsing still works) until the reset.
- Migrations: Render free has no pre-deploy step. Run `python -m alembic upgrade head` from `backend/` on your PC when a migration is added.
- `backend/Dockerfile` is empty and not used (Render uses its native Python runtime).
- `POST /api/v1/places/recompute-scores` has no auth: anyone can call it once the API is public.
