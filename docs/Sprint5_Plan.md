# 🏃 Sprint 5 — Step-by-Step Plan

**Goal:** Complete the full TuniVerse platform — add JWT authentication & bookmarks, build the AI Personalized Trip Planner (`/planner` & `/itinerary/:id`), wire the remaining pages (`/home`, `/dashboard`, `/admin`), add PDF export & secondary utilities, run full-stack QA tests, and deploy Frontend (Vercel) + Backend (Render).  
**Features:** F02 (Personalized Itinerary Generator), F05 (Auth, Bookmarks, Saved Trips), F06 (Admin Knowledge Base CRUD & Re-indexing), Secondary Utilities (PDF Export, Weather, Currency), Deployment.  
**Output:** A complete, production-deployed TuniVerse web platform with public browsing + authenticated trip saving, AI itinerary building, admin management, and passing test suites.

---

## What Sprint 3 & Sprint 4 Delivered (Prerequisites)

| Item | Status |
|---|---|
| `places` table (`1,807` places, `1,140` photos) + `pgvector` embeddings + `conversations`/`messages` | ✅ Done (Sprints 1–3) |
| `/explore`, `/place/:id`, and `/chat` with `AIChatPanel` + SSE streaming + map pulsing sync | ✅ Done (Sprints 2–4) |
| `users`, `itineraries`, `itinerary_places`, `bookmarks` DB tables | ❌ Not created yet |
| `auth.py`, `itineraries.py`, `admin.py`, `Home`, `Planner`, `Itinerary`, `Dashboard`, `Admin` | ❌ Empty stubs |

---

## Work Split

> Step 1 creates the remaining DB tables together so both teammates work against the full schema in parallel. Ali owns Auth + Bookmarks + Dashboard + Landing Page; Racem owns the AI Itinerary Generator (`/planner` & `/itinerary/:id` + PDF export + map route lines) + Admin CRUD. Both finish Deployment & QA together.

| Step | Who | What | SP |
|---|---|---|---|
| 1 — Models & Alembic Migration | 👥 Together | `User`, `Itinerary`, `ItineraryPlace`, `Bookmark` models + `alembic upgrade head` | 3 SP |
| 2 — JWT Auth & Bookmarks API | 👤 **Ali** | `core/security.py`, `dependencies.py`, `auth_service.py`, `routes/auth.py`, bookmarks | 5 SP |
| 3 — AI Itinerary Generator API | 👤 **Racem** | `itinerary_service.py`, `routes/itineraries.py` (LLM + grounded `places` JSON route) | 6 SP |
| 4 — Admin CRUD & Re-index API | 👤 **Racem** | `routes/admin.py` (CRUD `/admin/places` + re-embed single/all places) | 4 SP |
| 5 — `/home` + Auth + `/dashboard` | 👤 **Ali** | `Navbar`, `AuthGuard`, `/home` landing page, Login/Register modal, `/dashboard` | 6 SP |
| 6 — `/planner` + `/itinerary/:id` + `/admin` | 👤 **Racem** | Trip wizard, day-by-day timeline + Leaflet route polyline, PDF export, `/admin` UI | 8 SP |
| 7 — QA Tests & Production Deploy | 👥 Together | `pytest` + `npm run build`, Weather/FX widgets, deploy Backend (Render) + Frontend (Vercel) | 4 SP |

**Ali total: ~14 SP** (Auth + Bookmarks + Home + AuthGuard + Dashboard)  
**Racem total: ~18 SP** (Itinerary Generator + Admin CRUD + Planner/Itinerary timeline + PDF export)

---

## Overview

```mermaid
flowchart TD
    S1["Step 1\n👥 Together\nMigrate users, itineraries,\nitinerary_places, bookmarks"] --> A
    S1 --> B

    subgraph A["👤 Ali"]
        A1["Step 2\nJWT Auth +\nBookmarks API"] --> A2["Step 5\nNavbar + /home +\n/dashboard"]
    end

    subgraph B["👤 Racem"]
        B1["Step 3\nAI Itinerary\nGenerator API"] --> B2["Step 4\nAdmin CRUD +\nRe-index API"]
        B2 --> B3["Step 6\n/planner + /itinerary/:id\n+ PDF + /admin UI"]
    end

    A2 --> S7["Step 7\n👥 Together\nQA Suite + Deploy\n(Render & Vercel)"]
    B3 --> S7
```

---

## Step 1 — Remaining Models & Alembic Migration 👥 Together

### 1.1 Implement SQLAlchemy Models
Per [DB_Schema.md](file:///d:/ALL_PROJECTS/TuniVerse/docs/DB_Schema.md):
- `backend/app/models/user.py`: `User` (`id`, `email`, `name`, `password_hash`, `role` `'user' | 'admin'`, timestamps)
- `backend/app/models/itinerary.py`:
  - `Itinerary` (`id`, `user_id` nullable FK, `title`, `region`, `duration_days`, `budget_tier` `'budget'|'mid'|'luxury'`, `num_travelers`, `interest_tags`, `notes`)
  - `ItineraryPlace` (`id`, `itinerary_id` FK, `place_id` FK, `day_number`, `order_in_day`, `tip`)
  - `Bookmark` (`user_id` PK/FK, `place_id` PK/FK, `created_at`)

### 1.2 Migrate Supabase Schema
```bash
cd backend
alembic revision --autogenerate -m "add users itineraries and bookmarks"
alembic upgrade head
```

---

## Step 2 — JWT Authentication & Bookmarks API 👤 Ali

### 2.1 Security & Dependencies (`backend/app/core/security.py` & `dependencies.py`)
- Hash passwords with `bcrypt` / `passlib` (never store plaintext).
- Issue & verify HS256 JWT Bearer tokens using `settings.SECRET_KEY` (24h expiry).
- Dependencies: `get_current_user`, `get_optional_user` (for guest preview routes), `require_admin` (`role == "admin"`).

### 2.2 Auth & Bookmarks Endpoints
- `backend/app/schemas/user.py` & `backend/app/services/auth_service.py`
- `backend/app/api/v1/routes/auth.py`:
  - `POST /api/v1/auth/register`
  - `POST /api/v1/auth/login`
  - `GET /api/v1/auth/me`
- Bookmarks endpoints (mounted under `places.py` or `bookmarks.py`):
  - `GET /api/v1/bookmarks` (authenticated user's saved places)
  - `POST /api/v1/bookmarks/{place_id}` & `DELETE /api/v1/bookmarks/{place_id}`

---

## Step 3 — AI Itinerary Generator Service & API 👤 Racem

### 3.1 Schemas & Service (`backend/app/schemas/itinerary.py` & `services/itinerary_service.py`)
- Input parameters: `region`, `duration_days` (`1..7`), `budget_tier` (`budget | mid | luxury`), `num_travelers`, `interest_tags` (`["monument", "beach", "cultural", ...]`).
- **Grounded generation workflow:**
  1. Filter/retrieve top candidate `places` in the requested `region` & `interest_tags` from Supabase (combining `pgvector` similarity + `recommendation_score`).
  2. Prompt LLM to organize a **realistic day-by-day schedule** (`Day 1..N`) using **only real `place_id`s** from the candidate pool, grouping nearby GPS coordinates per day with travel tips.
  3. Validate structured JSON output against Pydantic schema and persist `Itinerary` + `ItineraryPlace` rows (even for guest previews with `user_id=None`).

### 3.2 Routes (`backend/app/api/v1/routes/itineraries.py`)
- `POST /api/v1/itineraries` — generate + save itinerary
- `GET /api/v1/itineraries/{id}` — return full day-by-day itinerary with joined `Place` coordinates & photos
- `GET /api/v1/itineraries` — list logged-in user's saved trips

---

## Step 4 — Admin Knowledge Base CRUD & Re-Indexing 👤 Racem

### 4.1 Admin Routes (`backend/app/api/v1/routes/admin.py`, protected by `require_admin`)
- `GET /api/v1/admin/places` — paginated table listing
- `POST /api/v1/admin/places` — add new place (auto-generates `embedding` on create)
- `PUT /api/v1/admin/places/{id}` — edit place details (regenerates `embedding` if description/city changes)
- `DELETE /api/v1/admin/places/{id}` — remove entry
- `POST /api/v1/admin/reindex` — trigger embedding refresh for un-indexed places

---

## Step 5 — Frontend Navigation, `/home`, Auth UI & `/dashboard` 👤 Ali

### 5.1 Global `Navbar` & `AuthContext`
- Top navigation links: `Home`, `Explore`, `AI Assistant`, `Trip Planner`, plus `Login / Sign Up` or User Avatar (`Dashboard` & `Admin` if `role === "admin"`).
- Add `AuthGuard` wrapper protecting `/dashboard` and `/admin`.
- Add Bookmark ❤️ toggle button on `PlaceCard` and `PlaceDetail` when logged in.

### 5.2 Pages Owned by Ali
- **`frontend/src/pages/Home/index.tsx` (`/home`):** Hero banner introducing TuniVerse, quick search bar redirecting to `/explore?search=...`, featured Tunisian regions (`Greater Tunis`, `Cap Bon`, `Sahel`, `Djerba`, `South`, `North West`), quick CTA buttons to `/explore` & `/planner`.
- **`frontend/src/pages/Dashboard/index.tsx` (`/dashboard`):** Two clean tabs — **Saved Places (Bookmarks)** and **My Saved Itineraries** with direct links to `/place/:id` and `/itinerary/:id`.

---

## Step 6 — Frontend `/planner`, `/itinerary/:id`, PDF Export & `/admin` 👤 Racem

### 6.1 Trip Planner Wizard (`frontend/src/pages/Planner/index.tsx`)
- Multi-step or clean single-page form: **Region**, **Duration (1–7 days)**, **Budget Tier**, **Travelers**, **Interest Tags**.
- Calls `POST /api/v1/itineraries` with loading state, then navigates to `/itinerary/:id`.

### 6.2 Itinerary View & Map Route (`frontend/src/pages/Itinerary/index.tsx`)
- **Left column:** Day-by-day timeline tabs/cards (`Day 1`, `Day 2`...) showing ordered stops, thumbnails, cost estimates, and AI tips.
- **Right column:** Interactive `LeafletMap` rendering numbered pins per day + `<Polyline>` route connecting stops geographically.
- **PDF Export:** `"Export Travel Guide (PDF)"` button using `jspdf` / `react-to-print` generating a clean printable/downloadable itinerary guide.
- **Secondary Widgets (Optional Polish):** Region **Live Weather** badge (OpenWeatherMap API) & **Currency Converter** (`TND ↔ EUR / USD`).

### 6.3 Admin Panel (`frontend/src/pages/Admin/index.tsx`)
- Searchable table of `places` with Add / Edit / Delete modal and `"Re-index Embeddings"` action button.

---

## Step 7 — Full-Stack QA & Production Deployment 👥 Together

### 7.1 Automated & Manual Verification
- Complete backend unit/integration tests in `backend/tests/test_auth.py` and `backend/tests/test_places.py` (`pytest`).
- Run `npm run build` (`tsc && vite build`) + frontend tests (`vitest`).
- Verify CORS, JWT expiration handling, guest vs authenticated flows, and mobile layout.

### 7.2 Production Deployment (No Docker Needed for MVP)
1. **Backend (Render):**
   - Create Web Service pointing to `backend/`, build command `pip install -r requirements.txt`, start command `uvicorn app.main:app --host 0.0.0.0 --port $PORT`.
   - Set environment variables (`DATABASE_URL`, `SECRET_KEY`, `ENVIRONMENT=production`, LLM API key).
2. **Frontend (Vercel):**
   - Connect repo (`Root Directory: frontend`), build command `npm run build`, output `dist`.
   - Set `VITE_API_BASE_URL` pointing to the Render backend URL; add the Vercel URL to FastAPI `CORSMiddleware` `allow_origins`.

---

## ✅ Sprint 5 Definition of Done

| Deliverable | Done? |
|---|---|
| `users`, `itineraries`, `itinerary_places`, `bookmarks` tables migrated in Supabase | ☐ |
| JWT register/login/me + role-based `require_admin` working | ☐ |
| Bookmarks API + UI heart toggle on cards & detail page | ☐ |
| AI Trip Planner (`/planner` & `/itinerary/:id`) generating grounded day-by-day routes + map polylines | ☐ |
| PDF export of itineraries working cleanly | ☐ |
| `/home`, `/dashboard`, and `/admin` pages implemented & wired in `App.tsx` | ☐ |
| Backend `pytest` suite & `npm run build` passing with 0 errors | ☐ |
| Backend live on Render & Frontend live on Vercel talking to shared Supabase DB | ☐ |
