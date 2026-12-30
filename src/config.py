import os
from pathlib import Path
from dotenv import load_dotenv

load_dotenv()

DEFAULT_SEED_QUERIES = "YouTube,Weather,caching"
DEFAULT_ZENDESK_BASE_URL = "https://support.optisigns.com/api/v2/help_center/en-us"

def parse_seed_queries(value: str, default: str = DEFAULT_SEED_QUERIES) -> tuple[str, ...]:
    """ Parse comma-separated seed queries from env, fall back to default if empty. """
    raw_queries = value.strip() if value else default
    items = tuple(item.strip() for item in raw_queries.split(",") if item.strip())
    return items if items else tuple(item.strip() for item in default.split(",") if item.strip())

OPENAI_API_KEY = os.getenv("OPENAI_API_KEY")
OPENAI_MODEL = os.getenv("OPENAI_MODEL", "gpt-4.1-mini").strip()
VECTOR_STORE_ID = os.getenv("VECTOR_STORE_ID", "").strip()
VECTOR_STORE_NAME = os.getenv("VECTOR_STORE_NAME", "").strip()
MAX_ARTICLES = int(os.getenv("MAX_ARTICLES", 50))
OUTPUT_DIR = Path(os.getenv("OUTPUT_DIR", "data").strip() or "data")
ZENDESK_BASE_URL = os.getenv("ZENDESK_BASE_URL", DEFAULT_ZENDESK_BASE_URL).strip() or DEFAULT_ZENDESK_BASE_URL
SEED_QUERIES = parse_seed_queries(os.getenv("SEED_QUERIES", DEFAULT_SEED_QUERIES))
SEED_PER_PAGE = int(os.getenv("SEED_PER_PAGE", 5))

if MAX_ARTICLES < 30:
    raise ValueError("MAX_ARTICLES must be at least 30.")
if SEED_PER_PAGE < 1:
    raise ValueError("SEED_PER_PAGE must be at least 1.")