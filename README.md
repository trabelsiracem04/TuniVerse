# 🌍 TuniVerse — AI-Powered Tourism Platform for Tunisia

**🚀 Live app: [tuni-verse.vercel.app](https://tuni-verse.vercel.app/explore)** · API: [tuniverse.onrender.com](https://tuniverse.onrender.com/docs)

> The API runs on Render's free plan and sleeps after 15 minutes without traffic, so the first request can take about a minute.

> **Academic Project** — Dynamic Web Development (TP Développement Web Dynamique)  
> **Institution:** ENET'Com (École Nationale d'Électronique et des Télécommunications de Sfax)  
> **Class:** 2nd Year IDSD — Group 2IDSD2 (2026–2027)  
> **Team:** Ali Kchaou & Racem Trabelsi  

---

## 📖 About the Project

**TuniVerse** is a full-stack, intelligent web platform designed as a virtual travel assistant for Tunisia. It combines:
- 🏛️ **Explore Tunisia Directory:** Searchable and filterable catalog of attractions, monuments, hotels, and beaches with a map view.
- 🤖 **AI Assistant:** RAG chatbot that answers only from the places in the database and names the places it cites. It is available as a floating panel on Explore and as a full `/chat` page.
  - Understands regions ("in the south", "Cap Bon") and exclusions ("not in Tunis", "except Djerba"), and can split "one in the north and one in the south" into separate searches.
  - Shows answers as formatted text (bold text, bullet and numbered lists).
- 🧭 **Recommendation System:** Ranks places by rating quality (60%), popularity (25%) and page content (15%), re-ranked as place pages are viewed.
- 🗺️ **Interactive Leaflet Map:** Displays place pins synchronized with the filtered cards.
- 📍 **Place Details:** Full place page with similar places (same category or city).

> **Current Scope (MVP):**
> - Language: **English only** (multilingual FR/AR planned for v2)
> - Database: **Hosted on Supabase** (PostgreSQL 19 + pgvector)
> - Deployment: Frontend on **Vercel**, backend on **Render** (free plans), see [Deployment](#-deployment)

---

## 🛠️ Tech Stack

| Layer | Technology |
|---|---|
| **Frontend** | React 18 (Vite), TypeScript, Tailwind CSS, React Router, TanStack React Query, Axios, Leaflet / React Leaflet |
| **Backend** | Python 3.12+, FastAPI, SQLAlchemy 2.0, Alembic, Pydantic v2 |
| **Database** | Supabase (Cloud PostgreSQL 19 + pgvector) |
| **AI / RAG** | Google Gemini API (`google-genai`), `BAAI/bge-base-en-v1.5` embeddings (Sentence Transformers locally, Cloudflare Workers AI in production), pgvector |
| **Tests** | pytest (backend), Vitest + Testing Library + jsdom (frontend) |

---

## 🚀 Quick Start

### 1. Prerequisites
- Python 3.12+
- Node.js and npm
- Access to the team Supabase database connection string
- A Google Gemini API key (needed for chat answers)

### 2. Environment Setup
Copy the template and fill in real values:
```powershell
copy .env.example backend\.env
```
The backend reads `backend/.env` if it exists, otherwise the root `.env`. Never commit `.env`.

| Variable | Required | Default | Purpose |
|---|---|---|---|
| `DATABASE_URL` | ✅ | — | Supabase Postgres connection string (pooler, port `6543`). Used by the API, Alembic and the data scripts. |
| `SECRET_KEY` | ✅ | — | Long random string for signing tokens. |
| `ENVIRONMENT` | | `development` | `development` or `production`. |
| `GEMINI_API_KEY` | for chat | empty | Google Gemini API key ([get one](https://aistudio.google.com/apikey)). |
| `LLM_MODEL` | | `gemini-3.5-flash-lite` | Main model that writes chat answers. |
| `LLM_FALLBACK_MODEL` | | `gemini-3.1-flash-lite` | Used if the main model is busy (503/429) before any text is sent. Empty = no fallback. |
| `EMBEDDING_MODEL` | | `BAAI/bge-base-en-v1.5` | Sentence-transformers model for places and questions. |
| `EMBEDDING_DIM` | | `768` | Vector size; must match the pgvector column (re-embed if you change the model). |
| `WEAK_MATCH_CUTOFF` | | `0.45` | Below this best similarity, an unfiltered question is refused without calling the LLM. |

### 3. Install the Backend
```powershell
cd backend
python -m pip install -r requirements.txt
```

### 4. Set Up the Database (first time only)
From `backend/`, create the tables and the pgvector column:
```powershell
python -m alembic upgrade head
```
Then, from the project root, load the places and build their embeddings (the chat can't answer without them):
```powershell
python data/scripts/seed_database.py           # full catalog (or --hotels / --attractions)
python data/scripts/generate_embeddings.py     # only places with no embedding (--force to redo all)
```

### 5. Run the Backend
From `backend/`:
```powershell
python -m uvicorn app.main:app --reload
```

* API Docs (Swagger UI): **`http://localhost:8000/docs`**
* Health Check: **`http://localhost:8000/health`**

The embedding model loads once at startup (and downloads on the very first run), so the first chat answer is fast.

### 6. Run the Frontend
In a second terminal, from the project root:
```powershell
cd frontend
npm install
npm run dev
```

Open **`http://localhost:5173`**. Vite proxies `/api` to the backend on port 8000, so start the backend first.

| Route | Page |
|---|---|
| `/` | Redirects to `/explore` |
| `/explore` | Filters, place cards, map and the floating chat panel |
| `/chat` | Full-page chat |
| `/place/:id` | Place details and similar places |

The chat conversation is kept in one place for the whole app, so it stays (even while an answer is still streaming) when you open a place page and come back. Whether the chat panel is open is remembered for the browser tab.

---

## 🔌 API Endpoints (`/api/v1`)

| Method | Endpoint | Description |
|---|---|---|
| `GET` | `/places` | List places, filtered by `category`, `sub_category`, `city`, `search`; sorted by recommendation score (`limit`, `offset`). |
| `GET` | `/places/filters` | Available categories, sub-categories and cities. |
| `GET` | `/places/{id}` | Place details (also increments its view count and score). |
| `GET` | `/places/{id}/similar` | Places with the same category or city. |
| `POST` | `/places/recompute-scores` | Recalculate all recommendation scores. |
| `POST` | `/chat/stream` | Grounded chat answer as Server-Sent Events (`sources`, `notice`, `token`, `cited`, `error`, `done`). |

---

## ☁️ Deployment

| Part | Host | URL |
|---|---|---|
| Frontend (React + Vite) | Vercel (Hobby) | https://tuni-verse.vercel.app |
| Backend (FastAPI) | Render (Free) | https://tuniverse.onrender.com |
| Database | Supabase (Postgres + pgvector) | — |
| Embeddings | Cloudflare Workers AI (`@cf/baai/bge-base-en-v1.5`) | — |

Both are deployed from the `deploy` branch. The frontend reads the API address from `VITE_API_URL`; the backend uses `EMBEDDING_BACKEND=cloudflare` so no model is loaded in Render's 512 MB, and `CORS_ORIGINS` allows the Vercel site. Local development is unchanged.

Full step-by-step guide, settings and environment variables: [`docs/Deployment.md`](./docs/Deployment.md).

---

## 🧪 Tests

```powershell
# Backend (from backend/): chat pipeline, query parser (regions, exclusions) and recommendation score tests
python -m pytest

# Frontend (from frontend/): chat persistence and chat markdown tests
npm test
```

---

## 📁 Project Architecture & Docs

All specifications and sprint plans are stored in the [`docs/`](./docs) folder:

- 📄 [`docs/TuniVerse_Overview.md`](./docs/TuniVerse_Overview.md) — Comprehensive project overview and specifications.
- 🗂️ [`docs/TuniVerse_Backlog.md`](./docs/TuniVerse_Backlog.md) — Product backlog with user stories, acceptance criteria, and story points.
- 🏛️ [`docs/System_Design.md`](./docs/System_Design.md) — System architecture, data flow diagrams, and endpoint specifications.
- 🗄️ [`docs/DB_Schema.md`](./docs/DB_Schema.md) — ER diagram and database table schemas.
- 🤖 [`docs/RAG_Design_Decisions.md`](./docs/RAG_Design_Decisions.md) — Design choices behind the AI assistant.
- 🏃 Sprint plans: [`Sprint 1`](./docs/Sprint1_Plan.md) · [`Sprint 2`](./docs/Sprint2_Plan.md) · [`Sprint 3`](./docs/Sprint3_Plan.md) · [`Sprint 4`](./docs/Sprint4_Plan.md) · [`Sprint 5`](./docs/Sprint5_Plan.md)
- 🕸️ [`docs/Data_Collection.md`](./docs/Data_Collection.md) — Data collection: sources, scrapers, raw/processed datasets and how to rebuild them.
- ☁️ [`docs/Deployment.md`](./docs/Deployment.md) — Deploying to Vercel + Render (free), environment variables and troubleshooting.
- 🧰 [`data/scripts/README.md`](./data/scripts/README.md) — Data pipeline, seeding and embedding scripts.

---

## 📅 Sprint Progress

- [x] **Sprint 1 (Backend Foundation):** Place model, Supabase migration, filter API, recommendation system.
- [x] **Sprint 2 (Frontend Core):** FilterBar, PlaceCards list, Leaflet map synchronization.
- [x] **Sprint 3 (AI / RAG Pipeline):** Streaming chatbot (panel + `/chat` page), vector embeddings with pgvector, conversation kept across pages.
- [ ] **Sprint 4 (Auth & Itineraries):** JWT authentication, user bookmarks, itinerary generator.
- [ ] **Sprint 5 (Integration & Polish):** Place detail view and similar places ✅, deployment on Vercel + Render ✅.
