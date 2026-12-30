# Docs Vector Sync

Automated Zendesk Help Center scraper and delta sync worker that normalizes support articles into clean Markdown, uploads them via the OpenAI Files & Vector Stores API, and runs daily on Render via Docker Cron Job.

## Setup

1. Requires Python 3.10+ or Docker. Copy `.env.sample` to `.env` and set `OPENAI_API_KEY`.
2. Install dependencies:
   ```bash
   python -m pip install -r requirements.txt
   ```

## Run Locally & Test

- **One-shot sync (local):**
  ```bash
  python main.py
  ```
- **One-shot sync (Docker, runs once and exits `0`):**
  ```bash
  docker build -t docs-vector-sync .
  docker run --rm -e OPENAI_API_KEY=<your-openai-key> docs-vector-sync main.py
  ```
  After the first run, set `VECTOR_STORE_ID=vs_6b350833d7408191bb2d1a6a598599b7` (or copy `vector_store_id` from `last_run.json`) in `.env` to reuse the same store.
- **Unit tests:**
  ```bash
  python -m pytest -v
  ```

## Chunking & Delta Sync Strategy

- **HTML normalization:** Strips `nav`, `header`, `footer`, `aside`, `script`, and `style` elements while preserving ATX headings, fenced code blocks, and relative links (`data/<slug>.md`).
- **Chunking:** Uses OpenAI Vector Store `static` chunking (`800` max tokens, `200` overlap tokens). `Article URL:` markers are injected at the top, every ~1,200 characters (outside code blocks), and at the bottom so every chunk retains its citation URL.
- **Delta detection:** Remote files are named `article_<id>__<sha256[:12]>__<slug>.md`, enabling stateless `added` / `updated` / `skipped` detection and logging `files_embedded` and `chunks_embedded` without local state.

## Daily Job on Render (Docker Cron Job)

1. Push this repository to GitHub (includes [`render.yaml`](render.yaml) and [`Dockerfile`](Dockerfile)).
2. In the **Render Dashboard**, click **New + -> Blueprint** (or **New + -> Cron Job**) and connect this repository.
3. Render automatically detects `runtime: docker` and schedule `0 2 * * *` (`02:00 UTC` daily) from `render.yaml`.
4. Set secret environment variables in Render:
   - `OPENAI_API_KEY`: your OpenAI API key
   - `VECTOR_STORE_ID`: `vs_6b350833d7408191bb2d1a6a598599b7`
5. Click **Trigger Run** to test immediately and inspect the **Logs** tab (`added`, `updated`, `skipped`, `files_embedded`, `chunks_embedded`). Local/container runs also write [`sync_run.log`](sync_run.log) and [`last_run.json`](last_run.json).

## Assistant Sanity Check (OpenAI Playground)

Configured with `docs-vector-sync-store` (`vs_6b350833d7408191bb2d1a6a598599b7`) via File Search and the verbatim support prompt, tested with *"How do I add a YouTube video?"*:

![Assistant answering "How do I add a YouTube video?" with cited URL](assets/assistant_demo.jpg)
