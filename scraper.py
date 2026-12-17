"""Download a small, current set of OptiSigns Help Center articles as Markdown."""

from __future__ import annotations

import re
from pathlib import Path
from typing import Any

import requests
from bs4 import BeautifulSoup
from markdownify import markdownify


ENGLISH_LOCALE = "en-us"
ARTICLES_URL = f"https://support.optisigns.com/api/v2/help_center/{ENGLISH_LOCALE}/articles.json"
PAGE_SIZE = 100
MIN_ARTICLES = 30
REQUEST_TIMEOUT = 30
CORE_ARTICLE_IDS = ("18823504383891", "360016374813", "4414558295955", "360059386254")
YOUTUBE_ARTICLE_ID = "360051014713"


def _get_json(url: str, *, params: dict[str, Any] | None = None) -> dict[str, Any]:
    response = requests.get(url, params=params, timeout=REQUEST_TIMEOUT)
    response.raise_for_status()
    return response.json()


def _fetch_current_articles() -> list[dict[str, Any]]:
    articles: dict[str, dict[str, Any]] = {}
    url: str | None = ARTICLES_URL
    params: dict[str, Any] | None = {"per_page": PAGE_SIZE}

    while url and len(articles) < MIN_ARTICLES:
        payload = _get_json(url, params=params)
        params = None
        for article in payload.get("articles", []):
            article_id = str(article.get("id", ""))
            locale = str(article.get("locale", ENGLISH_LOCALE)).casefold()
            body = str(article.get("body", ""))
            if article_id and locale == ENGLISH_LOCALE and body.strip():
                articles.setdefault(article_id, article)
        url = payload.get("next_page")

    if len(articles) < MIN_ARTICLES:
        raise RuntimeError(f"Zendesk returned only {len(articles)} articles; need {MIN_ARTICLES}.")
    return list(articles.values())[:MIN_ARTICLES]


def _fetch_article_by_id(article_id: str) -> dict[str, Any]:
    """Fetch one published English article using a validated Zendesk id."""
    if not re.fullmatch(r"[1-9]\d*", str(article_id)):
        raise ValueError("Zendesk article ids must be positive decimal numbers.")

    url = f"https://support.optisigns.com/api/v2/help_center/articles/{article_id}.json"
    article = _get_json(url).get("article")
    if (
        not isinstance(article, dict)
        or str(article.get("id", "")) != article_id
        or str(article.get("locale", "")).casefold() != ENGLISH_LOCALE
        or not str(article.get("body", "")).strip()
    ):
        raise RuntimeError(f"Zendesk did not return the published English article {article_id}.")
    return article


def _fetch_core_articles() -> list[dict[str, Any]]:
    return [
        _fetch_article_by_id(article_id)
        for article_id in (*CORE_ARTICLE_IDS, YOUTUBE_ARTICLE_ID)
    ]


def _article_markdown(article: dict[str, Any]) -> tuple[str, str]:
    article_id = str(article.get("id", ""))
    title = str(article.get("title", "")).strip()
    article_url = str(article.get("html_url", "")).strip()
    if not article_id.isdigit() or not title or not article_url:
        raise ValueError("Article is missing its numeric id, title, or URL.")

    soup = BeautifulSoup(str(article.get("body", "")), "html.parser")
    for tag in list(soup.find_all(["script", "style", "nav", "aside", "header", "footer"])):
        tag.decompose()
    for tag in list(soup.find_all(True)):
        markers = [*tag.get("class", []), str(tag.get("id", ""))]
        if any(
            marker.casefold() in {"ad", "ads"}
            or marker.casefold().startswith(("ad-", "ads-", "advert", "sponsored"))
            for marker in markers
        ):
            tag.decompose()

    body = markdownify(
        str(soup),
        heading_style="ATX",
        strip=["script", "style", "nav", "aside", "header", "footer"],
    )
    chunks = re.split(r"(```.*?```)", body, flags=re.DOTALL)
    for index in range(0, len(chunks), 2):
        chunks[index] = re.sub(r"\n[ \t]*\n(?:[ \t]*\n)+", "\n\n", chunks[index])
    body = "".join(chunks).strip()
    if not body:
        raise ValueError(f"Article {article_id} has no visible content after cleanup.")
    content = f"# {title}\n\nArticle ID: {article_id}\nArticle URL: {article_url}\n"
    if body:
        content += f"\n{body}\n"
    else:
        content += "\n"
    return article_id, content


def scrape(output: Path) -> list[Path]:
    """Write 30 current articles plus a YouTube how-to, returning their paths."""
    articles = _fetch_current_articles()
    by_id = {str(article.get("id", "")): index for index, article in enumerate(articles)}
    for article in _fetch_core_articles():
        article_id = str(article.get("id", ""))
        if article_id in by_id:
            articles[by_id[article_id]] = article
        else:
            by_id[article_id] = len(articles)
            articles.append(article)

    output = Path(output)
    output.mkdir(parents=True, exist_ok=True)
    paths: list[Path] = []
    for article in articles:
        article_id, content = _article_markdown(article)
        path = output / f"article-{article_id}.md"
        path.write_text(content, encoding="utf-8")
        paths.append(path)
    return paths


if __name__ == "__main__":
    paths = scrape(Path("articles"))
    print(f"Scraped {len(paths)} articles to articles/")
