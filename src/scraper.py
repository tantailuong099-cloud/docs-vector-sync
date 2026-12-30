import hashlib
import re
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple
from urllib.parse import urljoin, urlencode
import requests
from bs4 import BeautifulSoup
from markdownify import markdownify
from src.config import ZENDESK_BASE_URL, OUTPUT_DIR, MAX_ARTICLES, SEED_QUERIES, SEED_PER_PAGE

def _normalize_help_center_url(base_url: str) -> str:
    """Normalize Zendesk Help Center base URL to include /api/v2/help_center/<locale>."""
    cleaned = base_url.strip().rstrip("/")
    if not cleaned:
        raise ValueError("ZENDESK_BASE_URL must not be empty.")
    if "/api/v2/help_center" not in cleaned:
        return f"{cleaned}/api/v2/help_center/en-us"
    if cleaned.endswith("/api/v2/help_center"):
        return f"{cleaned}/en-us"
    return cleaned


ARTICLE_LIST_URL = _normalize_help_center_url(ZENDESK_BASE_URL) + "/articles.json"
REQUEST_TIMEOUT = 30

def build_seed_search_urls(
    queries: Optional[Tuple[str, ...]] = None,
    per_page: Optional[int] = None,
    base_url: str = ZENDESK_BASE_URL
) -> Tuple[str, ...]:
    """ Build search URLs for seed queries. """
    queries = queries if queries else SEED_QUERIES
    per_page = per_page if per_page else SEED_PER_PAGE

    normalized_base = _normalize_help_center_url(base_url)
    help_center_root, _, locale = normalized_base.rpartition("/")
    search_url = "{0}/articles/search.json".format(help_center_root)
    return tuple(
        "{0}?{1}".format(
            search_url,
            urlencode({"query": query, "locale": locale or "en-us", "per_page": per_page}),
        )
        for query in queries
    )
  
def slugify(value: str) -> str:
    """ Create stables, filesystem-safem slug from an article title."""
    slug = re.sub(r"[^\w\s-]", "", value.lower(), flags=re.UNICODE)
    slug = re.sub(r"[\s_-]+", "-", slug).strip("-")
    return slug or "article"
  
def clean_html(html: str) -> str:
    """Remove page chrome and convert article content while preserving structure."""
    soup = BeautifulSoup(html or "", "html.parser")
    for element in soup(["script", "style", "nav", "footer", "header", "aside", "noscript"]):
        element.decompose()

    for pre in soup.find_all("pre"):
        if pre.find("code") is None:
            code = soup.new_tag("code")
            code.string = pre.get_text()
            pre.clear()
            pre.append(code)

    markdown = markdownify(
        str(soup),
        heading_style="ATX",
        bullets="-",
        strip=["img"],
    )
    markdown = re.sub(r"\n{3,}", "\n\n", markdown)
    return markdown.strip()
  
def _request_articles(
    url: str, params: Optional[Dict[str, Any]] = None
) -> Tuple[List[Dict[str, Any]], Optional[str]]:
    response = requests.get(url, params=params, timeout=REQUEST_TIMEOUT)
    response.raise_for_status()
    payload = response.json()
    articles = payload.get("articles")
    if articles is None:
        articles = payload.get("results", [])
    return articles, payload.get("next_page")
  
def fetch_articles(limit: int = MAX_ARTICLES) -> List[Dict[str, Any]]:
    """Fetch key support topic articles first, then paginate the Help Center listing."""
    if limit < 1:
        raise ValueError("Article limit must be positive.")

    collected: Dict[int, Dict[str, Any]] = {}
    for search_url in build_seed_search_urls():
        seeded_articles, _ = _request_articles(search_url)
        for article in seeded_articles:
            if (
                article.get("id") is not None
                and article.get("draft") is not True
                and str(article.get("body") or "").strip()
            ):
                collected.setdefault(article["id"], article)

    next_url: Optional[str] = ARTICLE_LIST_URL
    params: Optional[Dict[str, Any]] = {
        "per_page": 50,
        "sort_by": "updated_at",
        "sort_order": "desc",
    }
    while next_url and len(collected) < limit:
        page_articles, next_page = _request_articles(next_url, params)
        params = None
        for article in page_articles:
            if (
                article.get("id") is not None
                and article.get("draft") is not True
                and str(article.get("body") or "").strip()
            ):
                collected.setdefault(article["id"], article)
        next_url = urljoin(ARTICLE_LIST_URL, next_page) if next_page else None
    return list(collected.values())[:limit]
  
def _inject_article_url_markers(
    body: str, article_url: str, interval_chars: int = 1200
) -> str:
    """Repeat the Article URL between paragraphs so every 800-token chunk retains it."""
    if not article_url or not body:
        return body
    marker = "Article URL: {0}".format(article_url)
    blocks = body.split("\n\n")
    out: List[str] = []
    chars_since_marker = 0
    in_code_block = False

    for block in blocks:
        out.append(block)
        chars_since_marker += len(block) + 2
        if block.count("```") % 2 == 1:
            in_code_block = not in_code_block
        if not in_code_block and chars_since_marker >= interval_chars:
            out.append(marker)
            chars_since_marker = 0

    if not in_code_block and out and out[-1] != marker:
        out.append(marker)
    return "\n\n".join(out)


def _article_markdown(article: Dict[str, Any]) -> str:
    title = str(article.get("title") or "Untitled article").strip()
    article_url = str(article.get("html_url") or "").strip()
    body = clean_html(str(article.get("body") or ""))
    body_with_urls = _inject_article_url_markers(body, article_url)
    return "# {0}\n\nArticle URL: {1}\n\n---\n\n{2}\n".format(
        title, article_url, body_with_urls
    )


def scrape_articles(
    limit: int = MAX_ARTICLES, output_dir: Path = OUTPUT_DIR
) -> List[Dict[str, Any]]:
    """Fetch, filter, clean, hash, and save eligible articles."""
    output_dir = Path(output_dir)
    output_dir.mkdir(parents=True, exist_ok=True)
    saved: List[Dict[str, Any]] = []
    slug_counts: Dict[str, int] = {}

    for article in fetch_articles(limit):
        if article.get("draft") is True or not str(article.get("body") or "").strip():
            continue
        markdown = _article_markdown(article)
        content_hash = hashlib.sha256(markdown.encode("utf-8")).hexdigest()[:12]
        slug = slugify(str(article.get("title") or "article"))
        slug_counts[slug] = slug_counts.get(slug, 0) + 1
        filename_slug = slug if slug_counts[slug] == 1 else "{0}-{1}".format(slug, article["id"])
        local_path = output_dir / (filename_slug + ".md")
        local_path.write_text(markdown, encoding="utf-8")
        saved.append(
            {
                "id": int(article["id"]),
                "slug": slug,
                "filename_slug": filename_slug,
                "content_hash": content_hash,
                "markdown": markdown,
                "path": local_path,
            }
        )
    return saved