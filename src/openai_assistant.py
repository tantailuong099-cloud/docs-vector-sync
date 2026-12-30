"""Generate support answers using OpenAI Responses API and File Search."""

import re
from functools import lru_cache
from typing import Any, List, Optional

from openai import OpenAI

from src.config import (
    OPENAI_API_KEY,
    OPENAI_MODEL,
    VECTOR_STORE_ID,
    VECTOR_STORE_NAME,
)

SYSTEM_PROMPT = """You are OptiBot, the customer-support bot for OptiSigns.com.
• Tone: helpful, factual, concise.
• Only answer using the uploaded docs.
• Max 5 bullet points; else link to the doc.
• Cite up to 3 "Article URL:" lines per reply."""

_ARTICLE_URL_LINE = re.compile(r"(?im)^Article URL:\s*https?://\S+")
_SUPPORT_URL = re.compile(r"https://support\.optisigns\.com/[^\s)>\]\"']+")
_REMOTE_ARTICLE_ID = re.compile(r"^article_(\d+)__")
_BULLET_LINE = re.compile(r"^(\s*)(?:[-*+]|\d+[.)])\s+(.*)$")


def _limit_bullets(answer: str, max_bullets: int = 5) -> str:
    lines = answer.splitlines()
    bullet_indices = [
        idx for idx, line in enumerate(lines) if _BULLET_LINE.match(line)
    ]
    if len(bullet_indices) <= max_bullets:
        return answer
    kept = 0
    normalized: List[str] = []
    for line in lines:
        match = _BULLET_LINE.match(line)
        if not match:
            normalized.append(line)
            continue
        indent, text = match.groups()
        if not indent and kept < max_bullets:
            kept += 1
            normalized.append(line)
        else:
            normalized.append(text)
    return "\n".join(normalized)


def _extract_fallback_urls(response: Any) -> List[str]:
    urls: List[str] = []
    for item in getattr(response, "output", []) or []:
        if getattr(item, "type", None) == "file_search_call":
            for result in getattr(item, "results", []) or []:
                filename = str(getattr(result, "filename", "") or "")
                match = _REMOTE_ARTICLE_ID.match(filename)
                if match:
                    url = "https://support.optisigns.com/hc/en-us/articles/" + match.group(1)
                    if url not in urls:
                        urls.append(url)
    return urls[:3]


def _ensure_article_urls(answer: str, response: Any) -> str:
    if _ARTICLE_URL_LINE.search(answer):
        return answer
    urls: List[str] = []
    for url in _SUPPORT_URL.findall(answer):
        cleaned = url.rstrip(".,;:")
        if cleaned not in urls:
            urls.append(cleaned)
        if len(urls) == 3:
            break
    if not urls:
        urls = _extract_fallback_urls(response)
    if not urls:
        return answer
    citation_block = "\n".join("Article URL: " + url for url in urls[:3])
    return answer.rstrip() + "\n\n" + citation_block


class OpenAIConfigurationError(RuntimeError):
    """Raised when API credentials or the Vector Store are not configured."""


@lru_cache(maxsize=1)
def _client_for_key(api_key: str) -> OpenAI:
    return OpenAI(api_key=api_key)


def _resolve_vector_store(client: Any) -> str:
    if VECTOR_STORE_ID:
        return VECTOR_STORE_ID
    stores = client.vector_stores.list(limit=100)
    while True:
        data = list(getattr(stores, "data", []))
        for store in data:
            if getattr(store, "name", None) == VECTOR_STORE_NAME:
                return store.id
        if not getattr(stores, "has_more", False):
            break
        if not data:
            raise RuntimeError(
                "Vector Store listing has more pages but no entries."
            )
        stores = client.vector_stores.list(limit=100, after=data[-1].id)
    raise OpenAIConfigurationError(
        "No OpenAI Vector Store found. Run python main.py or set VECTOR_STORE_ID."
    )


def generate_answer(question: str, client: Optional[Any] = None) -> str:
    """Ask the Responses API to search the configured Vector Store."""
    if not OPENAI_API_KEY:
        raise OpenAIConfigurationError(
            "Set OPENAI_API_KEY or API_KEY before using OpenAI."
        )
    openai_client = client or _client_for_key(OPENAI_API_KEY)
    vector_store_id = _resolve_vector_store(openai_client)
    response = openai_client.responses.create(
        model=OPENAI_MODEL,
        instructions=SYSTEM_PROMPT,
        input=question,
        tools=[
            {
                "type": "file_search",
                "vector_store_ids": [vector_store_id],
            }
        ],
        include=["file_search_call.results"],
        max_output_tokens=800,
    )
    answer = response.output_text
    if not isinstance(answer, str) or not answer.strip():
        raise RuntimeError("OpenAI returned an empty answer.")
    return _limit_bullets(_ensure_article_urls(answer.strip(), response))
