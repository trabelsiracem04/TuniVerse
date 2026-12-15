# TuniVerse Data Pipeline & Tooling Scripts

Scripts for curating, formatting, seeding, and testing the TuniVerse knowledge base.

> 📚 Full documentation of the scrapers, data sources, raw/processed files and environment variables: [`docs/Data_Collection.md`](../../docs/Data_Collection.md).

---

## 🛠️ Active Scripts & Tools

| Script | Purpose | Usage Command |
| :--- | :--- | :--- |
| **`enrich_place_descriptions.py`** | Scrapes French Wikipedia summaries and translates to English with academic quota rotation. | `python data/scripts/enrich_place_descriptions.py --start el-Mida` |
| **`enrich_place_images.py`** | Fixes place images, fetches authentic Wikimedia photos, and eliminates duplicate fallback pictures. | `python data/scripts/enrich_place_images.py` |
| **`format_places_dataset.py`** | Formats tourist places into the exact 16-field schema (IDs 118+, regions, AMVPPC tickets, ratings). | `python data/scripts/format_places_dataset.py` |
| **`seed_database.py`** | Universal seeder for Supabase PostgreSQL (seeds hotels, attractions, or complete master catalog). | `python data/scripts/seed_database.py` (or `--hotels` / `--attractions`) |
| **`generate_embeddings.py`** | Embeds every place with the local sentence-transformers model and stores the vectors in `places.embedding` (needed by the AI chat). | `python data/scripts/generate_embeddings.py` (`--force` to re-embed all, `--dry-run` to preview) |
| **`test_recommendation.py`** | Quick check of the recommendation score. `--live` also tests re-ranking, adding 5 real views to the database. | `python data/scripts/test_recommendation.py` |
| **`test_db_connection.py`** | Verifies database connectivity to Supabase and checks active extensions. | `python data/scripts/test_db_connection.py` |

---

## 🧠 Recommendation Score Logic

Formula and constants: `backend/app/services/scoring.py`. Unit tests: `backend/tests/test_places.py`.

$$\text{recommendation\_score} = 0.60 \times \text{quality} + 0.25 \times \frac{\text{view\_count}}{\text{view\_count} + 20} + 0.15 \times \text{content}$$

- **Quality**: the rating on a 3-to-5 scale. Category default ratings count as a neutral 3.8, and hotel ratings count half.
- **Popularity**: diminishing returns; 20 views earn half of the points.
- **Content**: half for a real photo, half for a real description (full points from 200 characters).
- **Re-ranking**: viewing a place (`GET /api/v1/places/{id}`) updates that place's score only. After changing the formula or the data, rescore everything with `POST /api/v1/places/recompute-scores`; `seed_database.py` does it automatically.

---

## 🚀 Execution Flow

1. **Step 1: Scrape & Enrich Descriptions**
   ```bash
   python data/scripts/enrich_place_descriptions.py --start el-Mida
   ```

2. **Step 2: Format to 16-field Target Schema**
   ```bash
   python data/scripts/format_places_dataset.py
   ```

3. **Step 3: Fetch Real Place Photos** (after Step 2, which resets images)
   ```bash
   python data/scripts/enrich_place_images.py
   ```

4. **Step 4: Seed Database** (run `alembic upgrade head` in `backend/` first)
   ```bash
   python data/scripts/seed_database.py
   ```

5. **Step 5: Generate Embeddings for the AI Chat**
   ```bash
   python data/scripts/generate_embeddings.py
   ```

6. **Step 6: Verify Recommendation Engine**
   ```bash
   python data/scripts/test_recommendation.py
   ```
