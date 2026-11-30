# 🏃 Sprint 4 — Step-by-Step Plan

**Goal:** Build the in-page AI Assistant chat panel (`AIChatPanel`) inside `/explore`, stream live responses from `POST /api/v1/chat/stream` via `useStreamingChat`, and synchronize AI place recommendations directly with `PlaceCardList` scrolling and `LeafletMap` marker highlighting/pulsing.  
**Stories:** US-2.1 (AI Chat Panel UI — 11 SP) + US-2.3 (Chat Influences Map & Cards — 7 SP)  
**Output:** Users can open a collapsible AI travel assistant right beside the Explore map/cards, chat with live streaming tokens, click cited places, and watch recommended landmarks pulse gold on the map and scroll into view.

---

## What Sprint 3 Delivered (Prerequisites)

| Item | Status |
|---|---|
| `pgvector` enabled & `1,807` places embedded in Supabase | ✅ Required from Sprint 3 |
| `POST /api/v1/chat/stream` SSE endpoint yielding `sources`, `token`, and `done` events | ✅ Required from Sprint 3 |
| `ExplorePage` (`/explore`) with `FilterBar`, `PlaceCardList`, `LeafletMap`, and `hoveredId` sync | ✅ Done in Sprint 2 |
| `frontend/src/hooks/useStreamingChat.ts` & `frontend/src/pages/Chat/index.tsx` | ❌ Empty stubs |

---

## Work Split

> Step 1 defines the shared TypeScript SSE contract together (20 min). After that, Ali owns the SSE hook + Chat Panel UI + inline source cards, while Racem owns Chat &rarr; Map/Card highlight synchronization + pulse animations + `/chat` standalone view.

| Step | Who | What | SP |
|---|---|---|---|
| 1 — Chat Types & SSE Contract | 👥 Together | Add `ChatMessage`, `ChatSourcePlace`, `ChatStreamEvent` to `types/index.ts` | 1 SP |
| 2 — `useStreamingChat` Hook | 👤 **Ali** | SSE `ReadableStream` consumer with abort, error handling, and `sources` capture | 4 SP |
| 3 — `AIChatPanel` Component | 👤 **Ali** | Collapsible side/drawer panel, starter prompts, live streaming bubbles, source chips | 6 SP |
| 4 — Chat &rarr; Map & Card Sync | 👤 **Racem** | Highlighted IDs state in `ExplorePage`, auto-scroll `PlaceCardList`, pulse marker CSS in `LeafletMap` | 5 SP |
| 5 — Standalone `/chat` Page | 👤 **Racem** | Wire `frontend/src/pages/Chat/index.tsx` & router route sharing `useStreamingChat` | 2 SP |
| 6 — End-to-End Integration Test | 👥 Together | Test streaming, starter prompts, map pulsing, card scrolling, and mobile layout | — |

**Ali total: ~10 SP** (`useStreamingChat` + `AIChatPanel` + starter prompts + inline source chips)  
**Racem total: ~8 SP** (Chat &rarr; Map/Card highlight state, CSS pulse marker, auto-scroll, `/chat` route)

---

## Overview

```mermaid
flowchart TD
    S1["Step 1\n👥 Together\nChat Types &\nSSE Contract"] --> A
    S1 --> B

    subgraph A["👤 Ali"]
        A1["Step 2\nuseStreamingChat.ts\n(SSE ReadableStream)"] --> A2["Step 3\nAIChatPanel UI +\nStarter Prompts"]
    end

    subgraph B["👤 Racem"]
        B1["Step 4\nExplorePage Sync:\nScroll Cards + Pulse Map"] --> B2["Step 5\nStandalone /chat\nPage + Route"]
    end

    A2 --> S6["Step 6\n👥 Together\nEnd-to-End Chat ↔ Map Test"]
    B2 --> S6
```

---

## Step 1 — Chat Types & SSE Contract 👥 Together

### 1.1 Update `frontend/src/types/index.ts`
```ts
export interface ChatSourcePlace {
  id: number;
  name: string;
  city: string;
  category: string;
  cover_image?: string | null;
  latitude: number;
  longitude: number;
  rate: number;
}

export interface ChatMessage {
  id: string;
  role: "user" | "assistant";
  content: string;
  sources?: ChatSourcePlace[];
  isStreaming?: boolean;
}
```

### 1.2 Confirm Vite Proxy Streaming (`frontend/vite.config.ts`)
Verify `/api` proxy does not buffer SSE responses so tokens arrive in real time at `http://localhost:5173/api/v1/chat/stream`.

---

## Step 2 — Build `useStreamingChat` Hook 👤 Ali

### 2.1 Implement `frontend/src/hooks/useStreamingChat.ts`
- State managed:
  - `messages: ChatMessage[]`
  - `isStreaming: boolean`
  - `conversationId: number | null`
  - `highlightedPlaces: ChatSourcePlace[]` (places returned by the latest AI reply)
  - `error: string | null`
- `sendMessage(text: string, activeFilters?: PlaceFilters)`:
  1. Appends user message + empty placeholder assistant message (`isStreaming: true`).
  2. Uses `fetch("/api/v1/chat/stream", { method: "POST", body, signal: abortController.signal })` (needed instead of `EventSource` because `POST` carries JSON payload).
  3. Parses incoming SSE chunks line-by-line (`data: {...}\n\n`):
     - `type === "sources"` &rarr; attaches `sources` to the assistant message AND updates `highlightedPlaces`.
     - `type === "token"` &rarr; appends `content` live into the active assistant message bubble.
     - `type === "done"` &rarr; stores `conversation_id`, sets `isStreaming = false`.
- `stopStreaming()` & `clearChat()` helpers.

---

## Step 3 — Build `AIChatPanel` Component 👤 Ali

### 3.1 Create `frontend/src/components/AIChatPanel/index.tsx`
- **Toggleable / Collapsible Design:**
  - Floating toggle button in `/explore` (e.g. `"Ask TuniVerse AI ✨"` button on the bottom-right / header).
  - Opens as a sleek collapsible drawer/panel (`w-full sm:w-[380px]`) overlaying or docking beside the map without hiding the Explore results.
- **Empty State Starter Prompts:**
  - *"Best beaches near Sousse?"*
  - *"Top Roman historical sites in Tunisia"*
  - *"Free cultural spots in Tunis Medina"*
  - *"Quiet mountain nature parks in the North West"*
- **Message Bubbles & Source Cards:**
  - User messages aligned right (Tunisian green `#1a7f5a`), assistant messages aligned left (clean white/slate card).
  - Below assistant replies that cite places, render compact clickable **Source Place Chips** (photo thumbnail + name + city):
    - Hovering a chip highlights that place (`onHover(place.id)`) on the map.
    - Clicking a chip focuses the map on that landmark or navigates to `/place/:id`.
- **Input Bar:** Textarea/input with Enter-to-send, Send button, and Stop button while streaming.

---

## Step 4 — Chat &rarr; Map & Card Synchronization 👤 Racem

### 4.1 Wire `highlightedIds` in `frontend/src/pages/Explore/index.tsx`
- Pass `highlightedPlaces` / `highlightedIds: Set<number>` from `useStreamingChat` into `ExplorePage`.
- Also match mentioned place names from the streamed assistant text against loaded places as a fallback so every recommended landmark highlights reliably.
- Show a small banner chip on the Explore map/list: *"Showing X AI-recommended places — Clear"* so the user can reset highlights anytime.

### 4.2 Pulse Highlighted Pins in `frontend/src/components/LeafletMap/index.tsx`
- Update `LeafletMap` props to accept `highlightedIds?: Set<number>` and `focusPlace?: ChatSourcePlace | null`.
- Add a pulsing gold/emerald halo CSS class (`.tuniverse-ai-pulse-pin`) in `frontend/src/index.css`:
  - Distinct ring pulse animation (`@keyframes pulse-ring`) so AI-suggested dots stand out immediately from regular white/black-ring pins.
- When `highlightedPlaces` updates from an AI reply, smoothly pan/fit map bounds if the recommended places are outside the current viewport.

### 4.3 Auto-Scroll Matching Cards in `frontend/src/components/PlaceCardList/index.tsx`
- Add `ref` / `data-place-id={place.id}` to card wrappers.
- When a user clicks an AI-cited place chip (or when `highlightedIds` updates), call `scrollIntoView({ behavior: "smooth", block: "nearest" })` and highlight the card border in gold/emerald (`ring-2 ring-accent`).

---

## Step 5 — Standalone `/chat` Page 👤 Racem

### 5.1 Implement `frontend/src/pages/Chat/index.tsx` & Register Route
- Reuse `useStreamingChat` inside a full-page conversational layout at `/chat` (with a larger message viewport + side preview column of cited place cards).
- Register `/chat` in `frontend/src/App.tsx` and add a quick navigation link in the Explore header (`"AI Assistant"`).

---

## Step 6 — End-to-End Test Checklist 👥 Together

- [ ] Clicking `"Ask TuniVerse AI"` opens the collapsible `AIChatPanel` inside `/explore`
- [ ] Clicking a starter prompt sends a query and streams tokens smoothly without refreshing the page
- [ ] Stop button aborts an active stream cleanly via `AbortController`
- [ ] Cited Tunisian places appear as clickable source chips under the assistant reply
- [ ] Recommended places pulse distinctly on the `LeafletMap`
- [ ] Matching `PlaceCard` in the left panel highlights and scrolls into view
- [ ] Clicking a source chip navigates to `/place/:id` (with back-navigation returning to `/explore`)
- [ ] `/chat` full-page route works and renders cleanly on desktop & mobile (`npm run build` passes with 0 TS errors)

---

## ✅ Sprint 4 Definition of Done

| Deliverable | Done? |
|---|---|
| `ChatMessage` & `ChatSourcePlace` TypeScript types added to `frontend/src/types/index.ts` | ☐ |
| `useStreamingChat` hook streaming SSE tokens, capturing sources, and supporting abort | ☐ |
| `AIChatPanel` integrated into `/explore` with collapsible toggle & starter prompts | ☐ |
| Inline clickable source place chips inside assistant replies | ☐ |
| `LeafletMap` pulsing CSS markers for AI-recommended places | ☐ |
| `PlaceCardList` auto-scroll & highlight ring for AI-recommended places | ☐ |
| Standalone `/chat` page wired in `App.tsx` | ☐ |
| `npm run build` (`tsc && vite build`) passes with 0 errors and E2E checklist verified | ☐ |
