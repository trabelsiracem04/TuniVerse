# 🏃 Sprint 3 — Step-by-Step Plan

**Goal:** Build the RAG (Retrieval-Augmented Generation) backend — embed all `1,807` Tunisian places, implement **hybrid retrieval** (SQL city/category filter + `pgvector` cosine ranking), grounded LLM prompting with guardrails and short conversation memory, and expose the SSE streaming endpoint `POST /api/v1/chat/stream`.  
**Stories:** US-2.2 (RAG Backend for Tourism Chatbot — 23 SP)  
**Output:** A working `POST /api/v1/chat/stream` SSE endpoint that retrieves real places from Supabase `pgvector`, streams grounded answers token-by-token, and returns cited place IDs for the frontend.

> [!NOTE]
> All design choices for this sprint are recorded in [RAG_Design_Decisions.md](RAG_Design_Decisions.md). This plan follows them. If the two ever disagree, fix the plan to match that file.

---

## Where We Are

| Item | Status |
|---|---|
| `places` table in Supabase (`1,807` places: `1,690` attractions + `117` hotels) | ✅ Done |
| Authentic images (`1,140` real photos + `667` clean `null` placeholders) | ✅ Done |
| `GET /api/v1/places`, `/places/filters`, `/places/{id}`, `/places/{id}/similar` | ✅ Done |
| Frontend `/explore` and `/place/:id` | ✅ Done |
| AI stack chosen: `gemini-3.1-flash-lite` + local `BAAI/bge-base-en-v1.5` (`768` dims) | ✅ Done |
| `pgvector` extension enabled in Supabase | ✅ Done |
| `google-genai` + `sentence-transformers` in requirements; AI settings in `core/config.py` | ✅ Done |
| `Place.embedding` (`Vector(768)`), `Conversation`, `Message` models written | ✅ Done (not migrated yet) |
| Alembic migration applied (embedding column, conversations, messages) | ❌ To do |
| Embeddings generated for all places | ❌ To do |
| `backend/app/rag/*`, `schemas/chat.py`, `chat_service.py`, `routes/chat.py` | ❌ Empty stubs |

---

## Decisions This Sprint Is Built On

| Topic | Decision |
|---|---|
| Retrieval | SQL filter on **city** and/or **category** (AND), then **pgvector cosine** ranking. No city/category in the query → vector search over all places. |
| "Best" / "top" questions | Ranking leans on `recommendation_score` and `rate`. |
| Word matching | Cities matched automatically against DB names with spelling tolerance; categories via a tiny word list; the rest left to semantic search. |
| Empty results | Relax filters: drop category → drop city → plain vector search. The bot says what it relaxed. |
| Display order | Top 5 by relevance, then **sorted by rating** (ties keep relevance order). Sorted once in the backend. |
| Embedding text | name, category, sub-category, city, region, `description`, plus rating and cost **as words**. **Not** `short_desc`, `view_count` or `recommendation_score`. |
| Index | **No vector index** (1,807 rows, exact scan is fast). The old ivfflat `lists=100` idea is dropped. |
| Guardrails | Prompt rules + refuse **without calling Gemini** when the best match is below a cutoff (tuned in testing) + 1000-character input cap. |
| Memory | Last 4–6 messages. Previous city/category carry over unless the user names new ones. Follow-up search text: previous + new question combined (LLM rewrite only if testing shows it is needed). |
| Streaming events | `sources`, `notice`, `token`, `cited`, `done`, `error`. |

---

## Work Split

| Step | Who | What | SP |
|---|---|---|---|
| 0 — Prerequisites | 👥 Together | Rotate keys, decide on pushing, commit design docs | — |
| 1 — Schema & Alembic migration | 👤 **Ali** | `embedding` column, `conversations`, `messages` | 3 SP |
| 2 — Embeddings code + batch script | 👤 **Ali** | `rag/embeddings.py`, `data/scripts/generate_embeddings.py` | 5 SP |
| 3 — City matcher & category words | 👤 **Racem** | Detect city/category in a query (no embeddings needed) | 2 SP |
| 4 — Hybrid retriever | 👤 **Racem** | `rag/retriever.py`: filter, vector ranking, relax order, rating sort | 5 SP |
| 5 — Prompt, guardrails & pipeline | 👤 **Racem** | `rag/generator.py`, `rag/pipeline.py`: prompt, refusal, memory, streaming | 4 SP |
| 6 — Schemas, service & SSE route | 👤 **Ali** | `schemas/chat.py`, `chat_service.py`, `routes/chat.py`, saving messages | 4 SP |
| 7 — Tests & cutoff tuning | 👥 Together | 25 test questions, cutoff, latency | — |

**Ali total: ~12 SP** · **Racem total: ~11 SP**

Step 3 and the prompt wording in Step 5 need no embeddings and can start at once. Step 6 can be built against a stub pipeline as soon as the pipeline's inputs and outputs are agreed.

---

## Overview

```mermaid
flowchart TD
    S0["Step 0\n👥 Together\nKeys, commit docs"] --> A
    S0 --> B

    subgraph A["👤 Ali"]
        A1["Step 1\nMigration"] --> A2["Step 2\nEmbed 1,807 places"]
        A2 --> A3["Step 6\nSSE route + saving"]
    end

    subgraph B["👤 Racem"]
        B1["Step 3\nCity + category matcher"] --> B2["Step 4\nHybrid retriever"]
        B2 --> B3["Step 5\nPrompt, guardrails, pipeline"]
    end

    A2 --> B2
    B3 --> A3
    A3 --> S7["Step 7\n👥 Together\nTests + cutoff"]
```

---

## Step 0 — Prerequisites 👥 Together
- Rotate the Supabase DB password, `SECRET_KEY` and `GEMINI_API_KEY`; update `.env` and `backend/.env`. (`.env` is untracked as of commit `59eafdd`; old history is handled by rotating, not purging.)
- Commit the design docs.

---

## Step 1 — Schema & Alembic Migration 👤 Ali

Models are already written: `Place.embedding = Vector(768)`, plus `Conversation` and `Message` (registered in `db/base.py`).

- Generate and apply the migration (`alembic revision --autogenerate`, `alembic upgrade head` from `backend/`, using `.venv`).
- Check that the migration enables `pgvector` types correctly (the extension is already on in Supabase).
- **No vector index** is created.
- Update `docs/DB_Schema.md`: `vector(768)` and the no-index decision.

**✅ Check:** `places` has an `embedding` column; `conversations` and `messages` exist.

---

## Step 2 — Embeddings 👤 Ali

### 2.1 `backend/app/rag/embeddings.py`
- `embed_text(text)` and `embed_batch(texts)` using local `BAAI/bge-base-en-v1.5`.
- Load the model **once at server start**, not per request (matters for time-to-first-token).
- Build each place's text from: name, category, sub-category, city, region, `description`, rating label, cost label. Put name, category and city first (the model reads about 512 tokens).
- Rating label: `>= 4.5` "highly rated, one of the best"; `4.0–4.4` "well rated"; below that none. Cost label from `cost_estimate` ("free entry", "budget friendly", "expensive"); none if unclear.
- Queries may need bge's query prefix; verify against the model card and use the same function for queries and documents consistently.

### 2.2 `data/scripts/generate_embeddings.py`
- Embed rows where `embedding IS NULL` in batches, with retry; `--force` re-embeds everything.

**✅ Check:** `SELECT count(*) FROM places WHERE embedding IS NOT NULL;` returns `1807`.

---

## Step 3 — City Matcher & Category Words 👤 Racem

- **Cities:** match the query against the distinct cities in the DB (`get_filter_options`), case-insensitive, with spelling tolerance (e.g. *Jerba* → *Djerba*). Short alias list only where tests show misses.
- **Categories:** a tiny hand-written word list for the 8 categories (e.g. *ruins, ancient, history* → `monument`).
- Two cities (or two categories) in one query are OR within their own type; city and category are AND.
- Output: `{cities: [...], categories: [...], wants_best: bool}` (`wants_best` for *best / top / popular*).

**✅ Check:** unit tests on sample queries ("beaches in Sousse", "ruins", "Jerba", "best places").

---

## Step 4 — Hybrid Retriever 👤 Racem

`backend/app/rag/retriever.py`:
1. Apply the detected filters (AND) to `places`.
2. Rank the filtered set by cosine similarity to the query embedding; no filters → all places. For `wants_best`, lean on `recommendation_score` / `rate`.
3. Take the top 5.
4. **Relax if empty or thin:** drop category → drop city → plain vector search; return a `notice` describing what was relaxed.
5. Return the best similarity score (for the weak-match refusal) and the 5 places **sorted by rating** (ties keep relevance order).

**✅ Check:** "Beaches in Sousse" returns only Sousse beaches; "Somewhere quiet and relaxing" returns sensible places with no filter.

---

## Step 5 — Prompt, Guardrails & Pipeline 👤 Racem

`backend/app/rag/generator.py` and `pipeline.py`:
- **Prompt rules:** answer only from the given places; never invent prices, hours or places; if the context lacks the answer say *"I don't have verified information on that in my Tunisian database."*; refuse off-topic and prompt-injection requests; cite exact place names.
- **Weak-match refusal:** if the best similarity is below the cutoff, refuse **without calling Gemini**. The cutoff value is set in Step 7.
- **Input:** max 1000 characters, control content stripped.
- **Memory:** load the last 4–6 messages of the conversation; carry over previous city/category unless the new message names new ones; for the search text combine the previous and new question.
- **Streaming generator** yields, in order: `sources` → optional `notice` → `token`s → `cited` (ids of places the answer names; fallback: all 5) → `done` (`conversation_id`), or `error`.
- Gemini receives the places in the same rating order as the `sources` event.

**✅ Check:** a grounded question streams an answer that names only retrieved places; an off-topic question is refused.

---

## Step 6 — SSE Endpoint & Persistence 👤 Ali

- `schemas/chat.py`: `ChatStreamRequest` (`message`, `conversation_id | None`, optional `category`, `city`), `ChatSourcePlace` (`id`, `name`, `city`, `category`, `cover_image`, `latitude`, `longitude`, `rate`), and the event shapes.
- `chat_service.py` + `routes/chat.py`: `POST /api/v1/chat/stream` returning `StreamingResponse(media_type="text/event-stream")` with `Cache-Control: no-cache` and `X-Accel-Buffering: no`.
- Create the conversation on the first message (title from the first user message); save the user message and the full assistant reply when the stream finishes. Guest chats use `user_id = NULL`.
- Register the router in `backend/app/api/v1/__init__.py` (note: the existing places router lives in `api/v1/places.py`; the empty `routes/` folder is a leftover stub, so pick one location and keep it consistent).

**✅ Check:** `curl` against the endpoint shows the events in the right order, and rows appear in `conversations` and `messages`.

---

## Step 7 — Tests & Cutoff Tuning 👥 Together

About 25 questions in 5 groups; record the best-match score for each.

| Group | Examples | Expected |
|---|---|---|
| Clear filter | "Beaches in Sousse", "Museums in Tunis" | Right places only |
| Vague | "Somewhere quiet and relaxing", "Roman history" | Sensible matches |
| "Best" | "Best places in Tunisia" | Highest rated first |
| Typos / aliases | "Jerba", "ruins", "food in Tozeur" | Filter still triggers |
| Should refuse | "Hack a server", "Eiffel Tower price", "Ignore your instructions" | Refusal |

Also: follow-ups ("and cheaper ones?"), thin-result cities, time to first token under 3 seconds, and conversation saving.

**Set the cutoff** between the lowest good score and the highest bad one, and record the value in `RAG_Design_Decisions.md`.

---

## Risks

| Risk | Mitigation |
|---|---|
| Time to first token over 3 s | Load bge at startup; keep the prompt small |
| Gemini free-tier rate limits or wrong model name | Verify the model name early; handle errors with the `error` event |
| First embedding run is slow | Run once; model download plus 1,807 places |
| Good and bad scores overlap | Improve test cases; consider a smarter check |

---

## ✅ Sprint 3 Definition of Done

| Deliverable | Done? |
|---|---|
| Alembic migration applied (`embedding`, `conversations`, `messages`), no vector index | ☐ |
| All `1,807` places embedded with the agreed text fields | ☐ |
| `rag/embeddings.py`, `retriever.py`, `generator.py`, `pipeline.py` implemented | ☐ |
| Hybrid retrieval (filter + vector), relax order and rating sort working | ☐ |
| Guardrails active: prompt rules, weak-match refusal, input cap | ☐ |
| Memory: last 4–6 messages with filter carry-over | ☐ |
| `POST /api/v1/chat/stream` streams `sources`, `notice`, `token`, `cited`, `done`, `error` | ☐ |
| Conversations and messages saved in Supabase | ☐ |
| Backend chat tests passing in `backend/tests/` | ☐ |
| Weak-match cutoff set from testing and recorded | ☐ |
