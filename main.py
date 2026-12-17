"""Run the daily scrape and vector-store sync once."""

from __future__ import annotations

import json
import os
from collections.abc import Callable, Mapping
from pathlib import Path
from typing import Any

Scrape = Callable[[Path], list[Path]]
Sync = Callable[[list[Path], str], dict[str, Any]]


def run_once(
    scrape: Scrape | None = None,
    sync: Sync | None = None,
    environ: Mapping[str, str] | None = None,
) -> dict[str, Any]:
    """Scrape articles, then upload the changed files to the vector store.

    ``scrape`` and ``sync`` are optional seams for tests; production uses the
    project's scraper and assistant modules.
    """
    environment = os.environ if environ is None else environ
    api_key = environment.get("API_KEY") or environment.get("GEMINI_API_KEY")
    if not api_key:
        raise RuntimeError("Set API_KEY or GEMINI_API_KEY before running the daily sync.")

    if scrape is None:
        from optibot.scraper import scrape as scrape_articles

        scrape = scrape_articles
    if sync is None:
        from optibot.assistant import sync as sync_articles

        sync = sync_articles

    paths = scrape(Path("articles"))
    return sync(paths, api_key)


def main() -> int:
    result = run_once()
    print(json.dumps(result, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())