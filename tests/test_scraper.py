import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from optibot import scraper


def article(article_id: int, title: str | None = None, body: str = "<p>Article body</p>") -> dict:
    title = title or f"Article {article_id}"
    return {
        "id": article_id,
        "title": title,
        "locale": "en-us",
        "html_url": f"https://support.optisigns.com/hc/en-us/articles/{article_id}",
        "body": body,
    }


class Response:
    def __init__(self, payload: dict) -> None:
        self.payload = payload

    def raise_for_status(self) -> None:
        pass

    def json(self) -> dict:
        return self.payload


class ScraperTests(unittest.TestCase):
    def test_scrape_paginates_and_writes_youtube_article_with_stable_ids(self) -> None:
        untranslated = article(2)
        untranslated["locale"] = "fr-fr"
        first_page = [article(1, body=""), untranslated, *[article(i) for i in range(3, 16)]]
        second_page = [
            article(
                i,
                body=(
                    "<h2>Setup</h2><p>Use <a href=\"/hc/en-us/articles/42\">this guide</a>.</p>"
                    "<pre><code>display_video()\n    preserve_indent()\n\n    preserve_blank_line()</code></pre>"
                    "<nav>Menu<script>do_not_keep()</script></nav>"
                    "<div class=\"advertisement\">Sponsored ad</div>"
                ) if i == 16 else "<p>Article body</p>",
            )
            for i in range(16, 33)
        ]
        core_articles = [
            article(18823504383891, "OptiSigns - Getting Started Guide"),
            article(360016374813, "Set Up, Add, or Unpair a Screen"),
            article(4414558295955, "Manage Playlists"),
            article(360059386254, "YouTube Playlist App"),
            article(360051014713, "How to Use YouTube with OptiSigns"),
        ]
        get = patch(
            "optibot.scraper.requests.get",
            side_effect=[
                Response({"articles": first_page, "next_page": "https://example.test/page/2"}),
                Response({"articles": second_page, "next_page": None}),
                *(Response({"article": item}) for item in core_articles),
            ],
        )

        with tempfile.TemporaryDirectory() as temp_dir, get as mock_get:
            paths = scraper.scrape(Path(temp_dir))
            self.assertEqual(len(paths), 35)
            self.assertFalse((Path(temp_dir) / "article-1.md").exists())
            self.assertFalse((Path(temp_dir) / "article-2.md").exists())
            self.assertEqual(paths[13].name, "article-16.md")
            self.assertEqual(paths[-1].name, "article-360051014713.md")
            self.assertEqual(
                {path.stem.removeprefix("article-") for path in paths[-5:]},
                {"18823504383891", "360016374813", "4414558295955", "360059386254", "360051014713"},
            )

            content = paths[13].read_text(encoding="utf-8")
            self.assertIn("Article ID: 16\nArticle URL: https://support.optisigns.com/hc/en-us/articles/16", content)
            self.assertIn("## Setup", content)
            self.assertIn("[this guide](/hc/en-us/articles/42)", content)
            self.assertIn("display_video()\n    preserve_indent()\n\n    preserve_blank_line()", content)
            self.assertNotIn("Menu", content)
            self.assertNotIn("do_not_keep", content)
            self.assertNotIn("Sponsored ad", content)
            self.assertEqual(mock_get.call_count, 7)
            self.assertEqual(
                [call.args[0] for call in mock_get.call_args_list[-5:]],
                [
                    f"https://support.optisigns.com/api/v2/help_center/articles/{article_id}.json"
                    for article_id in scraper.CORE_ARTICLE_IDS + (scraper.YOUTUBE_ARTICLE_ID,)
                ],
            )

    def test_article_path_does_not_depend_on_title(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            article_data = article(42, "Original title")
            article_list = [article(i) for i in range(1, 31)]
            article_list[0] = article_data
            with patch("optibot.scraper._fetch_current_articles", return_value=article_list), patch(
                "optibot.scraper._fetch_core_articles", return_value=[]
            ):
                first_path = scraper.scrape(Path(temp_dir))[0]
            article_data["title"] = "Updated title"
            article_list[0] = article_data
            with patch("optibot.scraper._fetch_current_articles", return_value=article_list), patch(
                "optibot.scraper._fetch_core_articles", return_value=[]
            ):
                second_path = scraper.scrape(Path(temp_dir))[0]

            self.assertEqual(first_path, second_path)
            self.assertIn("# Updated title", second_path.read_text(encoding="utf-8"))

    def test_fetch_article_by_id_validates_before_requesting(self) -> None:
        with patch("optibot.scraper.requests.get") as mock_get:
            for article_id in ("", "0", "42/other", "https://example.test/42"):
                with self.subTest(article_id=article_id), self.assertRaises(ValueError):
                    scraper._fetch_article_by_id(article_id)
            mock_get.assert_not_called()

    def test_fetch_article_by_id_rejects_wrong_id_or_locale(self) -> None:
        for response_article in (article(43), article(42)):
            response = Response({"article": response_article})
            if response_article["id"] == 42:
                response_article["locale"] = "fr-fr"
            with self.subTest(article=response_article), patch(
                "optibot.scraper.requests.get", return_value=response
            ), self.assertRaises(RuntimeError):
                scraper._fetch_article_by_id("42")


if __name__ == "__main__":
    unittest.main()
