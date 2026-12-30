# Docs Vector Sync

Automated Zendesk Help Center scraper and stateless delta-sync worker that normalizes support articles into clean Markdown, uploads them to an OpenAI Vector Store via API, and runs daily as a Dockerized Cron Job on Render.

## Setup

1. Requires Python 3.10+ or Docker. Copy `.env.sample` to `.env` and set `OPENAI_API_KEY`.
2. Install dependencies:
   ```bash
   python -m pip install -r requirements.txt
   ```

## Run Locally & Test

- **Local one-shot sync:** `python main.py`
- **Docker one-shot run (exits `0`):**
  ```bash
  docker build -t docs-vector-sync .
  docker run --rm -e OPENAI_API_KEY=<your-openai-key> docs-vector-sync main.py
  ```
  Set `VECTOR_STORE_ID=vs_6b350833d7408191bb2d1a6a598599b7` in `.env` after the first run to reuse the same store.
- **Unit tests:** `python -m pytest -v`

## Chunking Strategy

- **HTML-to-Markdown normalization:** Strips `nav`, `header`, `footer`, `aside`, `script`, and `style` elements while preserving ATX headings, fenced code blocks, and relative links in `data/<slug>.md`.
- **Static token chunking (`800` max tokens, `200` overlap):** Configured on the OpenAI Vector Store (`chunking_strategy.type = "static"`). An 800-token window keeps multi-step instructions and code blocks intact inside a single chunk, while a 200-token (25%) overlap prevents losing context across section boundaries.
- **Citation preservation across chunks:** Because `file_search` retrieves individual chunks rather than entire files, `Article URL:` markers are injected at the top, roughly every 1,200 characters (never inside fenced code blocks), and at the bottom of each article so every chunk carries its source URL.
- **Chunk count logging:** `estimate_chunks()` encodes each uploaded article with `tiktoken` (`cl100k_base`) using the same `800` / `200` stride (`600` tokens) to log `files_embedded` and `chunks_embedded`.

## Daily Job: Purpose & Behavior

- **Purpose:** Keep the AI assistant's knowledge base synchronized with the latest documentation automatically once per day (`0 2 * * *` via Render Docker Cron Job in [`render.yaml`](render.yaml)) without manual re-uploads or duplicate embedding costs.
- **How it works:**
  1. **Re-scrape & hash:** Fetches `>= 30` articles from the Help Center API, normalizes them to Markdown, and computes a `sha256[:12]` content hash per article.
  2. **Stateless delta detection:** Remote files are named `article_<id>__<sha256[:12]>__<slug>.md`, allowing the worker to compare remote hashes against freshly scraped content without any local database.
  3. **Delta-only upload:** Unchanged articles are `skipped`; new articles are `added`; modified articles upload the new version and wait for indexing `completed` before deleting the old file (`updated`).
- **Job logs & artifacts:** Each run logs `added`, `updated`, `skipped`, `deleted`, `files_embedded`, and `chunks_embedded` in the Render Cron Job **Runs / Logs** dashboard, as well as [`sync_run.log`](sync_run.log) and [`last_run.json`](last_run.json) for local/volume runs.

![Render daily cron job execution logs](assets/render_logs.png)

## Assistant Sanity Check (OpenAI Playground)

Configured with `docs-vector-sync-store` (`vs_6b350833d7408191bb2d1a6a598599b7`) via File Search and the verbatim support prompt, tested with *"How do I add a YouTube video?"*:

![Assistant answering "How do I add a YouTube video?" with cited URL](assets/assistant_demo.jpg)
