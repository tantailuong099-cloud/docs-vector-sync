"""One-shot entry point for the daily knowledge-base synchronization job."""

import json
import logging
import sys
import time
from datetime import datetime, timezone

from src.config import MAX_ARTICLES, OPENAI_API_KEY, OUTPUT_DIR
from src.scraper import scrape_articles
from src.vector_store import OpenAIVectorStoreSyncer


def main() -> int:
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s %(levelname)s %(message)s",
        handlers=[
            logging.StreamHandler(sys.stdout),
            logging.FileHandler("sync_run.log", encoding="utf-8"),
        ],
    )
    logger = logging.getLogger("kb_sync")
    started_at = time.monotonic()
    timestamp = datetime.now(timezone.utc).isoformat()
    run_record = {
        "timestamp_utc": timestamp,
        "duration_sec": 0,
        "provider": "openai",
        "vector_store_id": "",
        "scraped": 0,
        "added": 0,
        "updated": 0,
        "skipped": 0,
        "deleted": 0,
        "chunks_embedded": 0,
        "status": "failed",
    }
    logger.info("Sync started at %s", timestamp)
    try:
        if not OPENAI_API_KEY:
            raise ValueError("Set OPENAI_API_KEY or API_KEY before starting the sync.")
        articles = scrape_articles(MAX_ARTICLES, OUTPUT_DIR)
        run_record["scraped"] = len(articles)
        if len(articles) < 30:
            raise RuntimeError(
                "Scraped only {0} eligible articles; at least 30 are required.".format(
                    len(articles)
                )
            )
        summary = OpenAIVectorStoreSyncer().sync(articles)
        run_record.update(
            {
                "vector_store_id": summary["vector_store_id"],
                "added": summary["added"],
                "updated": summary["updated"],
                "skipped": summary["skipped"],
                "deleted": summary["deleted"],
                "chunks_embedded": summary["chunks_embedded"],
                "status": "success",
            }
        )
        logger.info("Articles Scraped: %d", len(articles))
        logger.info("Provider: OpenAI")
        logger.info("Added: %d", summary["added"])
        logger.info("Updated: %d", summary["updated"])
        logger.info("Skipped: %d", summary["skipped"])
        logger.info("Deleted: %d", summary["deleted"])
        logger.info("Files Embedded: %d", summary["files_embedded"])
        logger.info("Chunks Embedded: %d", summary["chunks_embedded"])
        return 0
    except Exception:
        logger.exception("Sync failed")
        raise
    finally:
        run_record["duration_sec"] = round(time.monotonic() - started_at, 3)
        with open("last_run.json", "w", encoding="utf-8") as artifact:
            json.dump(run_record, artifact, indent=2)
            artifact.write("\n")


if __name__ == "__main__":
    raise SystemExit(main())
