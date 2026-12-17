"""Sync Markdown articles to Gemini File Search and answer cited questions."""

from __future__ import annotations

import argparse
import hashlib
import logging
import math
import os
import re
import sys
import time
from io import BytesIO
from pathlib import Path
from typing import Any


STORE_DISPLAY_NAME = "m7k4-lantern"
MODEL = "gemini-3.5-flash-lite"
MAX_TOKENS_PER_CHUNK = 200
MAX_OVERLAP_TOKENS = 20
HASH_METADATA_KEY = "document_sha256"
SOURCE_METADATA_KEY = "source_name"
ARTICLE_URL_METADATA_KEY = "article_url"
SYSTEM_PROMPT = """You are OptiBot, the customer-support bot for OptiSigns.com.

• Tone: helpful, factual, concise.
• Only answer using the uploaded docs.
• Max 5 bullet points; else link to the doc.
• Cite up to 3 "Article URL:" lines per reply."""

logging.basicConfig(level=logging.INFO, format="%(levelname)s: %(message)s")
logging.getLogger("google_genai").setLevel(logging.WARNING)
logging.getLogger("google.genai").setLevel(logging.WARNING)
logging.getLogger("httpx").setLevel(logging.WARNING)
logger = logging.getLogger(__name__)


def _client(api_key: str) -> Any:
    from google import genai

    return genai.Client(api_key=api_key)


def _value(obj: Any, name: str, default: Any = None) -> Any:
    if isinstance(obj, dict):
        return obj.get(name, default)
    return getattr(obj, name, default)


def _metadata(document: Any) -> dict[str, Any]:
    metadata = _value(document, "custom_metadata", None) or []
    if isinstance(metadata, dict):
        return metadata
    return {
        _value(item, "key"): _value(item, "string_value")
        for item in metadata
        if _value(item, "key")
    }


def _find_store(client: Any) -> Any:
    for store in client.file_search_stores.list():
        if _value(store, "display_name") == STORE_DISPLAY_NAME:
            return store
    return None


def _get_store(client: Any) -> Any:
    store = _find_store(client)
    if store is None:
        raise RuntimeError(
            f"Gemini File Search store {STORE_DISPLAY_NAME!r} was not found; run sync first."
        )
    return store


def _wait_for_upload(client: Any, operation: Any) -> Any:
    while not _value(operation, "done", False):
        time.sleep(5)
        operation = client.operations.get(operation)
    error = _value(operation, "error")
    if error:
        raise RuntimeError(f"Gemini document upload failed: {error}")
    response = _value(operation, "response")
    if response is None:
        raise RuntimeError("Gemini completed the upload without returning a document.")
    return response


def _estimated_chunks(content: bytes) -> int:
    # shortcut: word-to-token conversion is approximate, replace if Gemini exposes actual counts.
    word_count = len(content.decode("utf-8").split())
    estimated_tokens = math.ceil(word_count * 1.3)
    return max(
        1,
        math.ceil(
            (estimated_tokens - MAX_OVERLAP_TOKENS)
            / (MAX_TOKENS_PER_CHUNK - MAX_OVERLAP_TOKENS)
        ),
    )


def _article_url(content: bytes) -> str | None:
    match = re.search(rb"(?m)^\s*Article URL:\s*(\S+)\s*$", content)
    return match.group(1).decode("utf-8") if match else None


def sync(paths: list[Path], api_key: str) -> dict[str, int]:
    """Upload changed Markdown articles and remove replaced remote documents."""
    if not api_key:
        raise ValueError("A Gemini API key is required.")

    sources = [(Path(path), Path(path).read_bytes()) for path in paths]
    names = [path.name for path, _ in sources]
    if len(set(names)) != len(names):
        raise ValueError("Source Markdown filenames must be unique.")

    client = _client(api_key)
    try:
        store = _find_store(client)
        if store is None:
            store = client.file_search_stores.create(
                config={
                    "display_name": STORE_DISPLAY_NAME,
                    "embedding_model": "models/gemini-embedding-2",
                }
            )

        documents = list(
            client.file_search_stores.documents.list(parent=store.name)
        )
        tracked: dict[str, list[Any]] = {}
        for document in documents:
            metadata = _metadata(document)
            source_name = metadata.get(SOURCE_METADATA_KEY)
            if source_name and metadata.get(HASH_METADATA_KEY):
                tracked.setdefault(source_name, []).append(document)

        result = {"added": 0, "updated": 0, "skipped": 0, "chunks": 0}
        for path, content in sources:
            digest = hashlib.sha256(content.replace(b"\r\n", b"\n")).hexdigest()
            previous = tracked.get(path.name, [])
            matching = [
                document
                for document in previous
                if _metadata(document).get(HASH_METADATA_KEY) == digest
                and _value(document, "state") in (None, "STATE_ACTIVE")
            ]

            if matching:
                result["skipped"] += 1
                keep = matching[0]
                for duplicate in previous:
                    if duplicate is not keep:
                        client.file_search_stores.documents.delete(
                            name=duplicate.name, config={"force": True}
                        )
                continue

            metadata = [
                {"key": HASH_METADATA_KEY, "string_value": digest},
                {"key": SOURCE_METADATA_KEY, "string_value": path.name},
            ]
            article_url = _article_url(content)
            if article_url:
                metadata.append(
                    {"key": ARTICLE_URL_METADATA_KEY, "string_value": article_url}
                )

            operation = client.file_search_stores.upload_to_file_search_store(
                file_search_store_name=store.name,
                file=BytesIO(content),
                config={
                    "display_name": path.name,
                    "mime_type": "text/markdown",
                    "custom_metadata": metadata,
                    "chunking_config": {
                        "white_space_config": {
                            "max_tokens_per_chunk": MAX_TOKENS_PER_CHUNK,
                            "max_overlap_tokens": MAX_OVERLAP_TOKENS,
                        }
                    },
                },
            )
            response = _wait_for_upload(client, operation)
            result["chunks"] += _estimated_chunks(content)

            for document in previous:
                if document.name != _value(response, "document_name"):
                    client.file_search_stores.documents.delete(
                        name=document.name, config={"force": True}
                    )

            result["updated" if previous else "added"] += 1

        logger.info(
            "Gemini File Search sync: added=%d updated=%d skipped=%d; "
            "estimated chunks uploaded=%d (200-token chunks, 20-token overlap; "
            "Gemini does not report an exact chunk count)",
            result["added"],
            result["updated"],
            result["skipped"],
            result["chunks"],
        )
        return result
    finally:
        client.close()


def ask(question: str, api_key: str) -> str:
    """Answer a question with Gemini File Search and return its cited sources."""
    if not api_key:
        raise ValueError("A Gemini API key is required.")
    client = _client(api_key)
    try:
        store = _get_store(client)
        interaction = client.interactions.create(
            model=os.getenv("GEMINI_MODEL", MODEL),
            input=question,
            system_instruction=SYSTEM_PROMPT,
            tools=[
                {
                    "type": "file_search",
                    "file_search_store_names": [store.name],
                }
            ],
        )
        answer: list[str] = []
        citations: list[str] = []
        for step in _value(interaction, "steps", []) or []:
            if _value(step, "type") != "model_output":
                continue
            for block in _value(step, "content", []) or []:
                if _value(block, "type") == "text" and _value(block, "text"):
                    answer.append(_value(block, "text"))
                for annotation in _value(block, "annotations", []) or []:
                    if _value(annotation, "type") != "file_citation":
                        continue
                    metadata = _value(annotation, "custom_metadata", {}) or {}
                    url = metadata.get(ARTICLE_URL_METADATA_KEY)
                    if url and url not in citations and len(citations) < 3:
                        citations.append(url)

        answer_text = "\n".join(answer).strip() or _value(
            interaction, "output_text", ""
        )
        if citations:
            answer_text += "\n\nSources:\n" + "\n".join(
                f"- Article URL: {url}" for url in citations
            )
        return answer_text
    finally:
        client.close()


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Ask the OptiBot support assistant.")
    parser.add_argument("question", nargs="+", help="Question for the assistant")
    args = parser.parse_args(argv)
    api_key = os.getenv("API_KEY") or os.getenv("GEMINI_API_KEY")
    if not api_key:
        print("Set API_KEY or GEMINI_API_KEY before asking a question.", file=sys.stderr)
        return 2
    try:
        print(ask(" ".join(args.question), api_key))
    except Exception as error:
        logger.error("Assistant request failed: %s", error)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
