"""One-shot entry point for running the Help Center scraper."""

import json
import logging
import sys
import time
from datetime import datetime, timezone

from src.config import MAX_ARTICLES, OUTPUT_DIR
from src.scraper import scrape_articles


def main() -> int:
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s %(levelname)s %(message)s",
        handlers=[
            logging.StreamHandler(sys.stdout),
            logging.FileHandler("scrape_run.log", encoding="utf-8"),
        ],
    )
    logger = logging.getLogger("kb_scraper")
    started_at = time.monotonic()
    timestamp = datetime.now(timezone.utc).isoformat()
    run_record = {
        "timestamp_utc": timestamp,
        "duration_sec": 0,
        "output_dir": str(OUTPUT_DIR),
        "scraped": 0,
        "status": "failed",
    }
    logger.info("Scrape started at %s", timestamp)
    try:
        articles = scrape_articles(MAX_ARTICLES, OUTPUT_DIR)
        run_record["scraped"] = len(articles)
        if len(articles) < 30:
            raise RuntimeError(
                "Scraped only {0} eligible articles; at least 30 are required.".format(
                    len(articles)
                )
            )
        run_record["status"] = "success"
        logger.info("Articles Scraped: %d", len(articles))
        logger.info("Output Directory: %s", OUTPUT_DIR)
        return 0
    except Exception:
        logger.exception("Scrape failed")
        raise
    finally:
        run_record["duration_sec"] = round(time.monotonic() - started_at, 3)
        with open("last_run.json", "w", encoding="utf-8") as artifact:
            json.dump(run_record, artifact, indent=2)
            artifact.write("\n")


if __name__ == "__main__":
    raise SystemExit(main())
