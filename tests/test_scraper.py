from types import SimpleNamespace

import pytest

import src.config as config
import src.scraper as scraper
from src.scraper import (
    _normalize_help_center_url,
    build_seed_search_urls,
    clean_html,
    fetch_articles,
    scrape_articles,
    slugify,
)


def test_clean_html_strips_nav_ads_and_scripts():
    result = clean_html(
        "<nav>navigation</nav><script>bad()</script><style>.x{}</style>"
        "<footer>footer</footer><main><p>Keep this</p></main>"
    )

    assert "navigation" not in result
    assert "bad()" not in result
    assert ".x" not in result
    assert "footer" not in result
    assert "Keep this" in result


def test_clean_html_preserves_headings_code_and_relative_links():
    result = clean_html(
        '<h2>Heading</h2><pre>print("hello")\nprint("world")</pre>'
        '<p><a href="/hc/en-us/articles/123">Guide</a></p>'
    )

    assert "## Heading" in result
    assert "```" in result
    assert 'print("hello")' in result
    assert "[Guide](/hc/en-us/articles/123)" in result


def test_slugify_normalizes_special_characters():
    assert slugify("How to Add YouTube! (2026)") == "how-to-add-youtube-2026"
    assert slugify("***") == "article"


def test_request_articles_reads_zendesk_search_results(monkeypatch):
    payload = {
        "results": [{"id": 42, "title": "YouTube Guide"}],
        "next_page": None,
    }
    monkeypatch.setattr(
        scraper.requests,
        "get",
        lambda *args, **kwargs: SimpleNamespace(
            raise_for_status=lambda: None,
            json=lambda: payload,
        ),
    )

    articles, next_page = scraper._request_articles("https://example.com/search.json")

    assert articles == [{"id": 42, "title": "YouTube Guide"}]
    assert next_page is None


def test_article_markdown_repeats_article_url_outside_code_blocks():
    para = "<p>" + ("word " * 150) + "</p>"
    article = {
        "title": "Long Guide",
        "html_url": "https://support.optisigns.com/hc/en-us/articles/999",
        "body": para + "<pre><code>x = 1\n\ny = 2</code></pre>" + para + para,
    }

    md = scraper._article_markdown(article)

    assert md.count("Article URL: https://support.optisigns.com/hc/en-us/articles/999") >= 3
    code_block = md.split("```")[1]
    assert "Article URL:" not in code_block


def test_parse_seed_queries_splits_csv_and_falls_back_when_empty():
    assert config.parse_seed_queries(" YouTube , , Weather , caching ") == (
        "YouTube",
        "Weather",
        "caching",
    )
    assert config.parse_seed_queries("") == ("YouTube", "Weather", "caching")
    assert config.parse_seed_queries(" , , ") == ("YouTube", "Weather", "caching")


def test_normalize_help_center_url_handles_root_and_locale_urls():
    assert (
        _normalize_help_center_url("https://support.optisigns.com")
        == "https://support.optisigns.com/api/v2/help_center/en-us"
    )
    assert (
        _normalize_help_center_url("https://support.optisigns.com/api/v2/help_center")
        == "https://support.optisigns.com/api/v2/help_center/en-us"
    )
    assert (
        _normalize_help_center_url("https://support.optisigns.com/api/v2/help_center/en-us/")
        == "https://support.optisigns.com/api/v2/help_center/en-us"
    )
    with pytest.raises(ValueError):
        _normalize_help_center_url("   ")


def test_build_seed_search_urls_constructs_zendesk_search_urls():
    urls = build_seed_search_urls(
        queries=("YouTube", "Screen Cast"),
        per_page=10,
        base_url="https://support.optisigns.com/api/v2/help_center/en-us",
    )

    assert urls == (
        "https://support.optisigns.com/api/v2/help_center/articles/search.json"
        "?query=YouTube&locale=en-us&per_page=10",
        "https://support.optisigns.com/api/v2/help_center/articles/search.json"
        "?query=Screen+Cast&locale=en-us&per_page=10",
    )


def test_fetch_articles_filters_drafts_deduplicates_and_respects_limit(monkeypatch):
    monkeypatch.setattr(
        scraper,
        "build_seed_search_urls",
        lambda: ("https://example.com/search.json?query=YouTube",),
    )

    def fake_request(url, params=None):
        if "search.json" in url:
            return (
                [
                    {"id": 1, "title": "Seed Article", "body": "<p>Seed</p>", "draft": False},
                    {"id": 2, "title": "Draft Seed", "body": "<p>Draft</p>", "draft": True},
                    {"id": 3, "title": "Empty Seed", "body": "   ", "draft": False},
                ],
                None,
            )
        return (
            [
                {"id": 1, "title": "Seed Article", "body": "<p>Duplicate</p>", "draft": False},
                {"id": 4, "title": "Page Article 1", "body": "<p>One</p>", "draft": False},
                {"id": 5, "title": "Page Article 2", "body": "<p>Two</p>", "draft": False},
            ],
            None,
        )

    monkeypatch.setattr(scraper, "_request_articles", fake_request)

    articles = fetch_articles(limit=2)

    assert [a["id"] for a in articles] == [1, 4]


def test_scrape_articles_writes_markdown_and_deduplicates_slugs(monkeypatch, tmp_path):
    monkeypatch.setattr(
        scraper,
        "fetch_articles",
        lambda limit: [
            {
                "id": 101,
                "title": "Same Title",
                "html_url": "https://support.optisigns.com/hc/en-us/articles/101",
                "body": "<p>First body</p>",
                "draft": False,
            },
            {
                "id": 102,
                "title": "Same Title",
                "html_url": "https://support.optisigns.com/hc/en-us/articles/102",
                "body": "<p>Second body</p>",
                "draft": False,
            },
        ],
    )

    saved = scrape_articles(limit=2, output_dir=tmp_path)

    assert [item["filename_slug"] for item in saved] == ["same-title", "same-title-102"]
    assert (tmp_path / "same-title.md").exists()
    assert (tmp_path / "same-title-102.md").exists()
    assert len(saved[0]["content_hash"]) == 12
    assert "# Same Title" in (tmp_path / "same-title.md").read_text(encoding="utf-8")
