# TuniVerse Data Collection & Scraping Pipeline

The `data/` folder holds everything that builds the TuniVerse places catalog: the raw collected
data, the scripts that scrape and enrich it, and the final JSON files that are loaded into
the Supabase `places` table.

> **Note:** `data/raw/` and `data/processed/` are listed in the root `.gitignore`, so the
> JSON datasets are **not** pushed to Git. Share them separately with teammates (for
> example as a zip) or they will have to rebuild them.

---

## 1. Overview

```
 raw/places.json  (OpenStreetMap + Wikidata export, 1,706 places)
        │
        │  (selection / merge step: no script for it in the repo, see §6)
        ▼
 processed/places_final.json  (1,690 attractions, multilingual names, Wikidata/Wikipedia links)
        │
        ├─► enrich_place_descriptions.py   French Wikipedia → English (MyMemory)
        │        writes descriptions back into places_final.json
        ▼
 format_places_dataset.py   16-field DB schema, city/region, category, price, rating
        │        reads hotels.json (117 hotels, IDs 1–117)
        ▼
 processed/attractions.json (IDs 118+)  +  processed/places_master.json (hotels + attractions = 1,807)
        │
        ├─► enrich_place_images.py   Wikidata / Wikipedia / Wikimedia Commons photos
        │        rewrites cover_image/images in attractions.json and places_master.json
        ▼
 seed_database.py   upsert into Supabase `places`
        ▼
 generate_embeddings.py   768-dim vectors in places.embedding (needed by the AI chat)
```

All scraping uses **free public APIs only** (Wikipedia, Wikidata, Wikimedia Commons, MyMemory).
None of them needs an API key.

---

## 2. Data Sources

| Source | What we take from it | Used by |
| :--- | :--- | :--- |
| **OpenStreetMap + Wikidata** | Place list with OSM ids (`node/…`, `way/…`, `relation/…`), Wikidata-only items (`wikidata/Q…`), names in EN/FR/AR, OSM category tags, GPS coordinates, Wikidata QID, Wikipedia link | `raw/places.json` → `processed/places_final.json` |
| **French Wikipedia** (REST `page/summary` + `w/api.php` search) | Article summary for places without a description | `enrich_place_descriptions.py` |
| **MyMemory Translation API** (`api.mymemory.translated.net`) | French → English translation of the summaries | `enrich_place_descriptions.py` |
| **Wikipedia (EN/FR/AR) REST API** | Article lead image | `format_places_dataset.py`, `enrich_place_images.py` |
| **Wikidata API** (property **P18** = image) | Canonical photo of the landmark | `enrich_place_images.py` |
| **Wikimedia Commons API** | File search by name, and GPS geosearch (200 m radius) | `enrich_place_images.py` |
| **Hotel booking listing** (images hosted on `image.resabooking.com`) | 117 hotels / resorts / guest houses with stars, city, photos, price | `processed/hotels.json` |
| **TripAdvisor** attraction listings | Name, rating, review count, category, governorate, image | `raw/csvjson.json`, `raw/csvjson_empty.json` (not used by any script yet) |
| **Hand-curated tables in code** | City/region centroids, Google Maps ratings of 37 iconic sites, AMVPPC heritage ticket prices, Unsplash category fallback images | `format_places_dataset.py` |

---

## 3. Data Files

### `data/raw/`

| File | Records | Content |
| :--- | :--- | :--- |
| `places.json` | 1,706 | OSM/Wikidata export. Fields: `id`, `name`, `name_en`, `name_fr`, `name_ar`, `category`, `subcategory`, `wikidata`, `wikipedia`, `wikipedia_url`, `latitude`, `longitude` (coordinates stored as strings). Main categories: `historic` (970), `park`, `attraction`, `museum`, `beach`, `culture`… |
| `csvjson.json` | 699 | TripAdvisor attractions **with** a rating: `place_name`, `place_url`, `primary_image_url`, `ranking_position`, `rating`, `review_count`, `category`, `description`, `governorate`. |
| `csvjson_empty.json` | 297 | TripAdvisor attractions **without** rating/reviews (same fields, no `governorate`). |

### `data/processed/`

| File | Records | Content / produced by |
| :--- | :--- | :--- |
| `places_final.json` | 1,690 | Cleaned attraction list (1,346 from OSM + 344 Wikidata-only items). Fields: `id`, `name_en`, `name_fr`, `name_ar`, `category`, `subcategory`, `description`, `latitude`, `longitude`, `wikidata`, `wikipedia_url`. Descriptions filled in place by `enrich_place_descriptions.py`. |
| `hotels.json` | 117 | Hotels already in the final 16-field schema (`category = accommodation`, sub-categories `hotel` / `resort` / `guest_house`, 17 cities), IDs 1–117. |
| `attractions.json` | 1,690 | Output of `format_places_dataset.py` (IDs 118+), images updated by `enrich_place_images.py`. |
| `places_master.json` | 1,807 | `hotels.json` + `attractions.json`. **This is the file seeded by default.** |
| `fr_checkpoint.json` | 1,219 keys | Cache of `enrich_place_descriptions.py`: place id → English description (empty string = nothing found). |
| `exact_images_cache.json` | 1,690 keys | Cache of `enrich_place_images.py`: attraction id → image URL. |
| `checkpoint.json` | 153 keys | Older description cache (OSM id → English text). Not read or written by any current script. |
| `image_cache.json` | 15 keys | Older image cache. Not read or written by any current script. |

### Final place schema (16 fields)

Every record in `hotels.json`, `attractions.json` and `places_master.json` has this shape,
which matches the `places` table:

```json
{
  "id": 118,
  "name": "Zembra and Zembretta Islands National Park",
  "city": "Kelibia",
  "region": "Cap Bon",
  "category": "nature",
  "sub_category": "national-park",
  "description": "…",
  "short_desc": "First sentence of the description.",
  "cover_image": "https://upload.wikimedia.org/…",
  "images": ["https://upload.wikimedia.org/…"],
  "latitude": 37.124224,
  "longitude": 10.833136,
  "cost_estimate": "Free",
  "view_count": 0,
  "rate": 4.2,
  "recommendation_score": 0.76
}
```

Categories: `accommodation` (hotels), `monument`, `nature`, `cultural`, `museum`, `beach`.

---

## 4. Scripts (`data/scripts/`)

Run every script **from the project root** (`D:\ALL_PROJECTS\TuniVerse`). Paths inside the
scripts are relative to the script file, so the working directory only matters for the
commands below.

### 4.1 `enrich_place_descriptions.py` (description scraper)

Fills the `description` of every place in `places_final.json` that has none.

For each place:
1. If `wikipedia_url` points to **fr.wikipedia.org**, fetch that article's summary.
2. Otherwise search French Wikipedia for `"<name_fr> Tunisie"` and accept the top result
   only if it shares a word of 4+ letters with the name.
3. Fall back to the same search with `name_en`.
4. Keep the first 2 sentences (max 400 characters) and translate FR → EN with MyMemory.
   The script rotates between 3 contact e-mails (the `de` parameter) to spread the free
   daily quota and switches to the next one when MyMemory returns a quota warning.

Politeness: 0.3–0.4 s pause between calls, 8 s timeout, custom `User-Agent`.
Progress is saved every 15 places to `places_final.json` and `fr_checkpoint.json`.

```powershell
python data/scripts/enrich_place_descriptions.py                 # all places without a description
python data/scripts/enrich_place_descriptions.py --test          # 3 places, nothing saved
python data/scripts/enrich_place_descriptions.py --start el-Mida # resume at the first missing place whose name contains "el-Mida"
python data/scripts/enrich_place_descriptions.py --start 764     # resume at step 764
```

With `--start`, cached results from that step onward are cleared so they are retried.

### 4.2 `format_places_dataset.py` (formatter)

Turns `places_final.json` into the 16-field schema.

- **IDs:** start right after the hotels (`len(hotels.json) + 1` = 118).
- **City / region:** keyword rules for famous sites (Carthage, El Jem, Dougga, Djerba…),
  otherwise the nearest of 36 hard-coded Tunisian city centroids.
- **Category / sub-category:** mapped from OSM tags and name keywords to
  `museum`, `beach`, `nature`, `cultural`, `monument`.
- **Description:** if still empty, a generated sentence ("X is an interesting … located in …").
  `short_desc` = first sentence (max 280 characters).
- **Image:** Wikipedia article thumbnail upscaled to 800 px, else an Unsplash image per category.
- **Price (`cost_estimate`):** AMVPPC heritage ticket prices (e.g. 12 TND for El Jem / Carthage /
  Dougga, 13 TND for the Bardo), otherwise `Free`.
- **Rating (`rate`) and initial `recommendation_score`:** hard-coded Google Maps ratings for 37 iconic
  sites, otherwise a baseline per category (3.9 – 4.3).

Writes `attractions.json` **and** rebuilds `places_master.json` (hotels + attractions).

```powershell
python data/scripts/format_places_dataset.py          # full run
python data/scripts/format_places_dataset.py --test   # first 5 places only (still writes the output files)
```

> ⚠️ Re-running this script overwrites the photos found by `enrich_place_images.py`,
> so run the image step again afterwards.

### 4.3 `enrich_place_images.py` (image scraper)

Finds a real photo for every attraction, trying 6 tiers in order:

1. **Wikidata P18** image of the place's QID (batch prefetched, 50 QIDs per call).
2. **Wikipedia article** lead image from `wikipedia_url`.
3. **Wikimedia Commons search** with the FR / AR / EN names + city or "Tunisie/Tunisia".
   The file title must contain a distinctive keyword of the name.
4. **Wikipedia search** (FR, then EN) with the same title check.
5. **Wikimedia Commons GPS geosearch** within 200 m of the coordinates.
6. Nothing found → `cover_image = null`, `images = []` (no stock photos).

Maps, flags, logos, coats of arms, stamps, etc. are rejected by file name, and only
JPEG/PNG/WebP files are accepted. URLs are cleaned and shortened to fit the
`VARCHAR(500)` column. Requests are rate-limited to ~4 per second across 3 threads with
automatic retry on HTTP 429/503.

Reads `attractions.json` + `places_final.json` (for names, QID and Wikipedia link), then
writes `attractions.json`, `places_master.json` and `exact_images_cache.json`.

```powershell
python data/scripts/enrich_place_images.py          # all attractions
python data/scripts/enrich_place_images.py --test   # 25 places, nothing saved
```

### 4.4 `seed_database.py` (loader)

Upserts places into the Supabase `places` table (insert, or update on the same `id`),
then prints the totals per category. Image URLs are sanitized again before insert.

```powershell
python data/scripts/seed_database.py                # places_master.json (falls back to attractions.json)
python data/scripts/seed_database.py --hotels       # hotels.json only
python data/scripts/seed_database.py --attractions  # attractions.json only
```

Requires the tables to exist: run `python -m alembic upgrade head` in `backend/` first.

### 4.5 `generate_embeddings.py` (vectors for the AI chat)

Builds one text per place (name, category, city/region, rating label, cost label,
description) and embeds it locally with sentence-transformers (`EMBEDDING_MODEL`,
768 dimensions by default), then stores it in `places.embedding`. It imports the backend code
(`backend/app`), so the backend dependencies must be installed (the root
`requirements.txt` includes them). The model downloads on the first run.

```powershell
python data/scripts/generate_embeddings.py               # only places with no embedding yet
python data/scripts/generate_embeddings.py --force       # re-embed every place
python data/scripts/generate_embeddings.py --dry-run     # print 5 sample texts, no DB writes
python data/scripts/generate_embeddings.py --batch-size 32
```

### 4.6 Check scripts

| Script | What it does |
| :--- | :--- |
| `test_db_connection.py` | Connects to Supabase, prints the Postgres version and whether the `vector` extension is enabled. ⚠️ The `.env` path is hard-coded to `d:\ALL_PROJECTS\TuniVerse\backend\.env`. |
| `test_recommendation.py` | Unit-tests the 60 % rating / 40 % views score formula, then simulates views on the live database and checks the re-ranking. |

---

## 5. Running the Full Pipeline

```powershell
# 0. Install dependencies (requests, SQLAlchemy, sentence-transformers…)
python -m pip install -r requirements.txt

# 1. Scrape missing descriptions (long: several API calls per place)
python data/scripts/enrich_place_descriptions.py

# 2. Format into the DB schema and rebuild places_master.json
python data/scripts/format_places_dataset.py

# 3. Scrape real photos (must come AFTER step 2)
python data/scripts/enrich_place_images.py

# 4. Create tables (first time), then load the data
cd backend; python -m alembic upgrade head; cd ..
python data/scripts/seed_database.py

# 5. Build embeddings for the chat
python data/scripts/generate_embeddings.py

# Optional checks
python data/scripts/test_db_connection.py
python data/scripts/test_recommendation.py
```

If you only need to load the existing data into a new database, skip steps 1–3.

---

## 6. Environment Variables

The scraping and formatting steps (4.1 – 4.3) need **no** environment variables and no API keys.

The database steps read `backend/.env` and then the root `.env` (see `.env.example`):

| Variable | Needed by | Notes |
| :--- | :--- | :--- |
| `DATABASE_URL` | `seed_database.py`, `generate_embeddings.py`, `test_db_connection.py`, `test_recommendation.py` | Supabase pooler connection string (port 6543). |
| `SECRET_KEY` | `generate_embeddings.py`, `test_recommendation.py` | Not used by them, but the backend settings they import refuse to start without it. |
| `EMBEDDING_MODEL` | `generate_embeddings.py` | Default `BAAI/bge-base-en-v1.5`. |
| `EMBEDDING_DIM` | `generate_embeddings.py` | Default `768`; must match the pgvector column. |

---

## 7. Known Gaps

- **No collection script for the raw inputs.** The repo has no code that produced
  `raw/places.json` (OSM/Wikidata export), `processed/hotels.json` (hotel listing) or
  `raw/csvjson*.json` (TripAdvisor), and no script that turns `raw/places.json` (1,706)
  into `processed/places_final.json` (1,690, including 344 Wikidata-only places).
  These files were built outside the current scripts.
- **TripAdvisor data is unused.** `raw/csvjson.json` and `raw/csvjson_empty.json` are not
  read by any script; ratings come from the hard-coded Google Maps table and category baselines.
- **`checkpoint.json` and `image_cache.json`** are leftovers of earlier script versions.
- **Datasets are git-ignored**, so a fresh clone has no data until it is copied in.
