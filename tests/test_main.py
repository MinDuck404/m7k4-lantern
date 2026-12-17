import json
import unittest
from pathlib import Path
from unittest.mock import patch

import main


class MainTests(unittest.TestCase):
    def test_run_once_scrapes_articles_and_syncs_with_api_key(self) -> None:
        calls = []
        paths = [Path("articles/article-1.md")]
        expected = {"added": 1, "updated": 2, "skipped": 3, "chunks": 4, "remote_delta": 3}

        def scrape(output: Path) -> list[Path]:
            calls.append(("scrape", output))
            return paths

        def sync(received_paths: list[Path], api_key: str) -> dict[str, int]:
            calls.append(("sync", received_paths, api_key))
            return expected

        result = main.run_once(scrape, sync, {"API_KEY": "test-key"})

        self.assertEqual(result, expected)
        self.assertEqual(calls, [("scrape", Path("articles")), ("sync", paths, "test-key")])

    def test_run_once_falls_back_to_gemini_key(self) -> None:
        received = []

        def sync(paths: list[Path], api_key: str) -> dict[str, int]:
            received.append(api_key)
            return {}

        main.run_once(lambda _: [], sync, {"GEMINI_API_KEY": "gemini-key"})
        self.assertEqual(received, ["gemini-key"])

    def test_run_once_rejects_missing_key_before_scraping(self) -> None:
        scraped = False

        def scrape(_: Path) -> list[Path]:
            nonlocal scraped
            scraped = True
            return []

        with self.assertRaisesRegex(RuntimeError, "API_KEY or GEMINI_API_KEY"):
            main.run_once(scrape, lambda *_: {}, {})
        self.assertFalse(scraped)

    def test_main_prints_sync_result_without_printing_key(self) -> None:
        result = {"added": 1, "updated": 0, "skipped": 2, "chunks": 1, "remote_delta": 1}
        with patch.object(main, "run_once", return_value=result), patch("builtins.print") as printer:
            self.assertEqual(main.main(), 0)

        printer.assert_called_once_with(json.dumps(result, sort_keys=True))
        self.assertNotIn("test-key", printer.call_args.args[0])


if __name__ == "__main__":
    unittest.main()