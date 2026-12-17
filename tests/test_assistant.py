"""Mocked tests for Gemini File Search sync and answering."""

import contextlib
import hashlib
import io
import os
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from optibot import assistant


def document(name: str, source: str, digest: str, state: str = "STATE_ACTIVE"):
    return SimpleNamespace(
        name=name,
        state=state,
        custom_metadata=[
            SimpleNamespace(key=assistant.SOURCE_METADATA_KEY, string_value=source),
            SimpleNamespace(key=assistant.HASH_METADATA_KEY, string_value=digest),
        ],
    )


class FakeClient:
    def __init__(self, documents=None, stores=None, upload_operation=None):
        self.store = SimpleNamespace(
            name="fileSearchStores/abc", display_name=assistant.STORE_DISPLAY_NAME
        )
        self.store_list = list(stores if stores is not None else [self.store])
        self.document_list = list(documents or [])
        self.upload_operation = upload_operation or SimpleNamespace(
            done=True,
            response=SimpleNamespace(
                document_name="fileSearchStores/abc/documents/new"
            ),
        )
        self.uploads = []
        self.deletions = []
        self.delete_configs = []
        self.events = []
        self.closed = False
        self.file_search_stores = SimpleNamespace(
            list=self.list_stores,
            create=self.create_store,
            documents=SimpleNamespace(
                list=self.list_documents, delete=self.delete_document
            ),
            upload_to_file_search_store=self.upload,
        )
        self.operations = SimpleNamespace(get=self.get_operation)
        self.interactions = SimpleNamespace(create=self.create_interaction)

    def list_stores(self):
        return self.store_list

    def create_store(self, *, config):
        self.created_config = config
        self.store_list = [self.store]
        return self.store

    def list_documents(self, *, parent):
        self.document_parent = parent
        return self.document_list

    def delete_document(self, *, name, config=None):
        self.events.append(("delete", name))
        self.deletions.append(name)
        self.delete_configs.append(config)

    def upload(self, **kwargs):
        self.events.append(("upload", None))
        self.uploads.append(kwargs)
        return self.upload_operation

    def get_operation(self, operation):
        return SimpleNamespace(
            done=True,
            response=SimpleNamespace(
                document_name="fileSearchStores/abc/documents/new"
            ),
        )

    def create_interaction(self, **kwargs):
        self.interaction_args = kwargs
        return self.interaction

    def close(self):
        self.closed = True


class SyncTests(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp_dir.cleanup)
        self.root = Path(self.temp_dir.name)

    def write(self, name="article.md", content="# Help\n"):
        path = self.root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(content, encoding="utf-8")
        return path

    def test_add_uploads_with_hash_url_and_chunking_metadata(self):
        content = (
            "# YouTube\n\n"
            + "video setup " * 200
            + "\nArticle URL: https://support.example/youtube\n"
        )
        path = self.write(content=content)
        client = FakeClient()

        with patch.object(assistant, "_client", return_value=client):
            result = assistant.sync([path], "mock-key")

        uploaded = client.uploads[0]
        metadata = {
            item["key"]: item["string_value"]
            for item in uploaded["config"]["custom_metadata"]
        }
        uploaded_content = path.read_bytes()
        self.assertEqual(result, {"added": 1, "updated": 0, "skipped": 0, "chunks": 3})
        self.assertEqual(uploaded["file_search_store_name"], client.store.name)
        self.assertEqual(uploaded["config"]["display_name"], path.name)
        self.assertEqual(uploaded["file"].getvalue(), uploaded_content)
        self.assertEqual(
            metadata[assistant.HASH_METADATA_KEY],
            hashlib.sha256(uploaded_content.replace(b"\r\n", b"\n")).hexdigest(),
        )
        self.assertEqual(
            metadata[assistant.ARTICLE_URL_METADATA_KEY],
            "https://support.example/youtube",
        )
        self.assertEqual(
            uploaded["config"]["chunking_config"]["white_space_config"],
            {"max_tokens_per_chunk": 200, "max_overlap_tokens": 20},
        )
        self.assertEqual(client.deletions, [])
        self.assertTrue(client.closed)

    def test_unchanged_document_is_skipped(self):
        path = self.write()
        content = path.read_bytes()
        prior = document(
            "old", path.name, hashlib.sha256(content.replace(b"\r\n", b"\n")).hexdigest()
        )
        client = FakeClient(documents=[prior])

        with patch.object(assistant, "_client", return_value=client):
            result = assistant.sync([path], "mock-key")

        self.assertEqual(result, {"added": 0, "updated": 0, "skipped": 1, "chunks": 0})
        self.assertEqual(client.uploads, [])
        self.assertEqual(client.deletions, [])

    def test_update_uploads_before_deleting_previous_document(self):
        path = self.write(content="# Updated article\n")
        prior = document("old", path.name, "old-hash")
        client = FakeClient(documents=[prior])

        with patch.object(assistant, "_client", return_value=client):
            result = assistant.sync([path], "mock-key")

        self.assertEqual(result["updated"], 1)
        self.assertEqual(client.events, [("upload", None), ("delete", "old")])
        self.assertEqual(client.delete_configs, [{"force": True}])

    def test_line_ending_changes_do_not_trigger_an_update(self):
        path = self.write()
        path.write_bytes(b"# Article\r\n\r\nDetails\r\n")
        prior_hash = hashlib.sha256(b"# Article\n\nDetails\n").hexdigest()
        client = FakeClient(documents=[document("existing", path.name, prior_hash)])

        with patch.object(assistant, "_client", return_value=client):
            result = assistant.sync([path], "mock-key")

        self.assertEqual(result, {"added": 0, "updated": 0, "skipped": 1, "chunks": 0})
        self.assertEqual(client.uploads, [])

    def test_failed_upload_keeps_previous_document(self):
        path = self.write(content="# Updated article\n")
        prior = document("old", path.name, "old-hash")
        operation = SimpleNamespace(done=True, error={"message": "failed"})
        client = FakeClient(documents=[prior], upload_operation=operation)

        with patch.object(assistant, "_client", return_value=client):
            with self.assertRaisesRegex(RuntimeError, "upload failed"):
                assistant.sync([path], "mock-key")

        self.assertEqual(client.deletions, [])
        self.assertTrue(client.closed)

    def test_waits_for_upload_operation(self):
        path = self.write()
        operation = SimpleNamespace(done=False)
        client = FakeClient(upload_operation=operation)

        with patch.object(assistant, "_client", return_value=client):
            with patch.object(assistant.time, "sleep") as sleep:
                result = assistant.sync([path], "mock-key")

        sleep.assert_called_once_with(5)
        self.assertEqual(result["added"], 1)

    def test_creates_store_with_deterministic_name(self):
        client = FakeClient(stores=[])
        with patch.object(assistant, "_client", return_value=client):
            result = assistant.sync([], "mock-key")

        self.assertEqual(client.created_config["display_name"], "m7k4-lantern")
        self.assertEqual(client.created_config["embedding_model"], "models/gemini-embedding-2")
        self.assertEqual(result, {"added": 0, "updated": 0, "skipped": 0, "chunks": 0})

    def test_duplicate_source_names_fail_before_remote_access(self):
        first = self.write("one/article.md")
        second = self.write("two/article.md")
        client = FakeClient()
        with patch.object(assistant, "_client", return_value=client):
            with self.assertRaisesRegex(ValueError, "filenames must be unique"):
                assistant.sync([first, second], "mock-key")
        self.assertEqual(client.uploads, [])
        self.assertFalse(client.closed)


class AskTests(unittest.TestCase):
    def test_uses_file_search_prompt_and_up_to_three_article_citations(self):
        urls = [f"https://support.optisigns.com/hc/en-us/articles/{i}" for i in range(1, 5)]
        content = [
            SimpleNamespace(
                type="text",
                text=f"Here is the answer. [Read more]({urls[0]})",
                annotations=[
                    SimpleNamespace(
                        type="file_citation",
                        custom_metadata={
                            assistant.ARTICLE_URL_METADATA_KEY: url,
                            assistant.SOURCE_METADATA_KEY: f"article-{index}.md",
                        },
                    )
                    for index, url in enumerate(urls, 1)
                ],
            )
        ]
        client = FakeClient()
        client.interaction = SimpleNamespace(
            steps=[SimpleNamespace(type="model_output", content=content)]
        )

        with patch.object(assistant, "_client", return_value=client):
            answer = assistant.ask("What support topics are available?", "mock-key")

        self.assertEqual(
            assistant.SYSTEM_PROMPT,
            """You are OptiBot, the customer-support bot for OptiSigns.com.

• Tone: helpful, factual, concise.
• Only answer using the uploaded docs.
• Max 5 bullet points; else link to the doc.
• Cite up to 3 "Article URL:" lines per reply.""",
        )
        self.assertEqual(
            client.interaction_args["input"][-1]["content"][0]["text"],
            "What support topics are available?",
        )
        self.assertEqual(client.interaction_args["system_instruction"], assistant.SYSTEM_PROMPT)
        self.assertEqual(
            client.interaction_args["tools"],
            [{"type": "file_search", "file_search_store_names": [client.store.name]}],
        )
        self.assertEqual(answer.count("https://"), 3)
        self.assertIn("Here is the answer.", answer)
        self.assertIn(f"- Article URL: {urls[0]}", answer)
        self.assertEqual(answer.count(urls[0]), 1)
        self.assertTrue(client.closed)

    def test_history_is_mapped_to_interaction_steps(self):
        client = FakeClient()
        client.interaction = SimpleNamespace(steps=[])

        with patch.object(assistant, "_client", return_value=client):
            assistant.ask(
                "Follow-up",
                "mock-key",
                history=[
                    {"role": "user", "content": "Hi"},
                    {"role": "assistant", "content": "Hello"},
                ],
            )

        self.assertEqual(
            client.interaction_args["input"],
            [
                {"type": "user_input", "content": [{"type": "text", "text": "Hi"}]},
                {"type": "model_output", "content": [{"type": "text", "text": "Hello"}]},
                {"type": "user_input", "content": [{"type": "text", "text": "Follow-up"}]},
            ],
        )

    def test_getting_started_topic_uses_its_canonical_article(self):
        client = FakeClient()
        client.interaction = SimpleNamespace(steps=[])

        with patch.object(assistant, "_client", return_value=client):
            assistant.ask("How do I get started on my first screen?", "mock-key")

        self.assertEqual(
            client.interaction_args["tools"][0]["metadata_filter"],
            'source_name="article-18823504383891.md"',
        )

    def test_youtube_video_topic_uses_basic_video_article(self):
        client = FakeClient()
        client.interaction = SimpleNamespace(steps=[])

        with patch.object(assistant, "_client", return_value=client):
            assistant.ask("How do I add a YouTube video?", "mock-key")

        self.assertEqual(
            client.interaction_args["tools"][0]["metadata_filter"],
            'source_name="article-360051014713.md"',
        )

    def test_youtube_playlist_topic_does_not_use_basic_video_article(self):
        client = FakeClient()
        client.interaction = SimpleNamespace(steps=[])

        with patch.object(assistant, "_client", return_value=client):
            assistant.ask("How do I add a YouTube playlist?", "mock-key")

        self.assertEqual(
            client.interaction_args["tools"][0]["metadata_filter"],
            'source_name="article-360059386254.md"',
        )

    def test_generic_playlist_topic_uses_playlist_article(self):
        client = FakeClient()
        client.interaction = SimpleNamespace(steps=[])

        with patch.object(assistant, "_client", return_value=client):
            assistant.ask("How do I create a playlist?", "mock-key")

        self.assertEqual(
            client.interaction_args["tools"][0]["metadata_filter"],
            'source_name="article-4414558295955.md"',
        )

    def test_uncited_answer_returns_insufficient_evidence(self):
        client = FakeClient()
        client.interaction = SimpleNamespace(
            steps=[
                SimpleNamespace(
                    type="model_output",
                    content=[SimpleNamespace(type="text", text="Unsupported answer.", annotations=[])],
                )
            ]
        )

        with patch.object(assistant, "_client", return_value=client):
            answer = assistant.ask("Question without a source", "mock-key")

        self.assertEqual(answer, assistant.INSUFFICIENT_EVIDENCE)

    def test_repeated_inline_article_url_markers_are_removed(self):
        url = "https://support.optisigns.com/hc/en-us/articles/360051014713-youtube"
        client = FakeClient()
        client.interaction = SimpleNamespace(
            steps=[
                SimpleNamespace(
                    type="model_output",
                    content=[
                        SimpleNamespace(
                            type="text",
                            text=(
                                "Use this.\nArticle URL: "
                                f"{url}\nArticle URL: {url}\n"
                            ),
                            annotations=[
                                SimpleNamespace(
                                    type="file_citation",
                                    custom_metadata={
                                        assistant.ARTICLE_URL_METADATA_KEY: url,
                                        assistant.SOURCE_METADATA_KEY: "article-360051014713.md",
                                    },
                                )
                            ],
                        )
                    ],
                )
            ]
        )

        with patch.object(assistant, "_client", return_value=client):
            answer = assistant.ask("How do I add a YouTube video?", "mock-key")

        self.assertEqual(answer.count("Article URL:"), 1)
        self.assertEqual(answer.count(url), 1)

    def test_bare_inline_article_url_marker_is_removed_without_losing_answer(self):
        url = "https://support.optisigns.com/hc/en-us/articles/360051014713-youtube"
        client = FakeClient()
        client.interaction = SimpleNamespace(
            steps=[
                SimpleNamespace(
                    type="model_output",
                    content=[
                        SimpleNamespace(
                            type="text",
                            text=f"Use YouTube.\nArticle URL: {url}",
                            annotations=[
                                SimpleNamespace(
                                    type="file_citation",
                                    custom_metadata={
                                        assistant.ARTICLE_URL_METADATA_KEY: url,
                                        assistant.SOURCE_METADATA_KEY: "article-360051014713.md",
                                    },
                                )
                            ],
                        )
                    ],
                )
            ]
        )

        with patch.object(assistant, "_client", return_value=client):
            answer = assistant.ask("How do I add a YouTube video?", "mock-key")

        self.assertTrue(answer.startswith("Use YouTube."))
        self.assertEqual(answer.count("Article URL:"), 1)
        self.assertEqual(answer.count(url), 1)

    def test_unverified_citation_is_rejected(self):
        client = FakeClient()
        client.interaction = SimpleNamespace(
            steps=[
                SimpleNamespace(
                    type="model_output",
                    content=[
                        SimpleNamespace(
                            type="text",
                            text="Unsupported answer.",
                            annotations=[
                                SimpleNamespace(
                                    type="file_citation",
                                    custom_metadata={
                                        assistant.ARTICLE_URL_METADATA_KEY: "https://example.com/article",
                                        assistant.SOURCE_METADATA_KEY: "article-1.md",
                                    },
                                )
                            ],
                        )
                    ],
                )
            ]
        )

        with patch.object(assistant, "_client", return_value=client):
            answer = assistant.ask("Question without a source", "mock-key")

        self.assertEqual(answer, assistant.INSUFFICIENT_EVIDENCE)

    def test_upload_polling_times_out_after_fixed_attempts(self):
        client = FakeClient()
        with patch.object(assistant, "MAX_UPLOAD_POLL_ATTEMPTS", 2):
            with patch.object(client.operations, "get", return_value=SimpleNamespace(done=False)):
                with patch.object(assistant.time, "sleep") as sleep:
                    with self.assertRaisesRegex(RuntimeError, "did not finish"):
                        assistant._wait_for_upload(client, SimpleNamespace(done=False))

        self.assertEqual(sleep.call_count, 2)

    def test_main_accepts_either_key_environment_variable_without_printing_it(self):
        client = FakeClient()
        client.interaction = SimpleNamespace(steps=[])
        output = io.StringIO()
        with patch.dict(os.environ, {"API_KEY": "mock-secret", "GEMINI_API_KEY": ""}):
            with patch.object(assistant, "_client", return_value=client):
                with contextlib.redirect_stdout(output):
                    status = assistant.main(["A", "question"])

        self.assertEqual(status, 0)
        self.assertNotIn("mock-secret", output.getvalue())
        self.assertEqual(client.interaction_args["input"][-1]["content"][0]["text"], "A question")

    def test_main_requires_a_key(self):
        output = io.StringIO()
        with patch.dict(os.environ, {"API_KEY": "", "GEMINI_API_KEY": ""}):
            with contextlib.redirect_stderr(output):
                status = assistant.main(["A question"])

        self.assertEqual(status, 2)
        self.assertIn("Set API_KEY or GEMINI_API_KEY", output.getvalue())


if __name__ == "__main__":
    unittest.main()
