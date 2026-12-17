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
MAX_UPLOAD_POLL_ATTEMPTS = 60
HASH_METADATA_KEY = "document_sha256"
SOURCE_METADATA_KEY = "source_name"
ARTICLE_URL_METADATA_KEY = "article_url"
INSUFFICIENT_EVIDENCE = "I couldn’t find enough information in the available support articles to answer that."
CANONICAL_ARTICLES = {
    "youtube": "article-360051014713.md",
    "youtube_playlist": "article-360059386254.md",
    "playlist": "article-4414558295955.md",
    "getting_started": "article-18823504383891.md",
}
SYSTEM_PROMPT = """You are OptiBot, the customer-support bot for OptiSigns.com.

• Tone: helpful, factual, concise.
• Only answer using the uploaded docs.
• Max 5 bullet points; else link to the doc.
• Cite up to 3 "Article URL:" lines per reply."""

logging.basicConfig(level=logging.INFO, format="%(levelname)s: %(message)s")
logging.getLogger("google_genai").setLevel(logging.WARNING)
logging.getLogger("google.genai").setLevel(logging.WARNING)
logging.getLogger("httpx").setLevel(logging.WARNING)
logging.getLogger("httpx2").setLevel(logging.WARNING)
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
    polls = 0
    while not _value(operation, "done", False) and polls < MAX_UPLOAD_POLL_ATTEMPTS:
        time.sleep(5)
        operation = client.operations.get(operation)
        polls += 1
    if not _value(operation, "done", False):
        raise RuntimeError(
            f"Gemini document upload did not finish after {MAX_UPLOAD_POLL_ATTEMPTS} checks."
        )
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


def _delete_document(client: Any, document: Any) -> None:
    client.file_search_stores.documents.delete(
        name=document.name, config={"force": True}
    )


def _upload_article(
    client: Any, store: Any, path: Path, content: bytes, digest: str
) -> Any:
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
    return _wait_for_upload(client, operation)


def _format_answer(interaction: Any) -> str:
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
                metadata = _metadata(annotation)
                url = metadata.get(ARTICLE_URL_METADATA_KEY)
                source_name = metadata.get(SOURCE_METADATA_KEY, "")
                match = re.fullmatch(
                    r"https://support\.optisigns\.com/hc/en-us/articles/(\d+)(?:-[^\s?#]*)?",
                    str(url or ""),
                )
                if not match or source_name != f"article-{match.group(1)}.md":
                    continue
                if url and url not in citations and len(citations) < 3:
                    citations.append(url)

    answer_text = "\n".join(answer).strip() or _value(
        interaction, "output_text", ""
    )
    if not citations:
        return INSUFFICIENT_EVIDENCE

    answer_text = re.sub(
        r"\[([^\]]+)\]\(https://support\.optisigns\.com/hc/en-us/articles/[^)]+\)",
        r"\1",
        answer_text,
    )
    answer_text = re.sub(
        r"(?im)[ \t]*Article URL:[ \t]*(?:https?://\S+)?", "", answer_text
    )
    answer_text = re.sub(
        r"https://support\.optisigns\.com/hc/en-us/articles/\S+", "", answer_text
    )
    answer_text = re.sub(r"(?im)^\s*Sources:\s*$", "", answer_text).strip()
    answer_text = re.sub(r"\n[ \t]*\n(?:[ \t]*\n)+", "\n\n", answer_text)
    if not answer_text:
        answer_text = INSUFFICIENT_EVIDENCE
    answer_text += "\n\nSources:\n" + "\n".join(
        f"- Article URL: {url}" for url in citations
    )
    return answer_text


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
                        _delete_document(client, duplicate)
                continue

            response = _upload_article(client, store, path, content, digest)
            result["chunks"] += _estimated_chunks(content)

            for document in previous:
                if document.name != _value(response, "document_name"):
                    _delete_document(client, document)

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


def ask(
    question: str, api_key: str, history: list[dict[str, str]] | None = None
) -> str:
    """Answer a question with Gemini File Search and return its cited sources."""
    if not api_key:
        raise ValueError("A Gemini API key is required.")
    client = _client(api_key)
    try:
        store = _get_store(client)
        input_steps = [
            {
                "type": "model_output" if turn["role"] == "assistant" else "user_input",
                "content": [{"type": "text", "text": turn["content"]}],
            }
            for turn in history or []
        ]
        input_steps.append(
            {"type": "user_input", "content": [{"type": "text", "text": question}]}
        )
        query = question.casefold()
        source_name = None
        if re.search(r"\byoutube\b", query) and re.search(r"\bplaylist\b", query):
            source_name = CANONICAL_ARTICLES["youtube_playlist"]
        elif re.search(r"\byoutube\b", query):
            source_name = CANONICAL_ARTICLES["youtube"]
        elif re.search(r"\bplaylist\b", query):
            source_name = CANONICAL_ARTICLES["playlist"]
        elif re.search(r"\b(getting started|first screen)\b", query):
            source_name = CANONICAL_ARTICLES["getting_started"]
        file_search = {
            "type": "file_search",
            "file_search_store_names": [store.name],
        }
        if source_name:
            file_search["metadata_filter"] = f'{SOURCE_METADATA_KEY}="{source_name}"'
        interaction = client.interactions.create(
            model=os.getenv("GEMINI_MODEL", MODEL),
            input=input_steps,
            system_instruction=SYSTEM_PROMPT,
            tools=[file_search],
        )
        return _format_answer(interaction)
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
