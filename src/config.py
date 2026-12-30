import os
from pathlib import Path
from dotenv import load_dotenv

load_dotenv()

OPENAI_API_KEY = os.getenv("OPENAI_API_KEY")
OPENAI_MODEL = os.getenv("OPENAI_MODEL", "gpt-4.1-mini").strip()
VECTOR_STORE_ID = os.getenv("VECTOR_STORE_ID", "").strip()
VECTOR_STORE_NAME = os.getenv("VECTOR_STORE_NAME", "").strip()