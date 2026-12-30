"""Stateless delta synchronization with the OpenAI Vector Stores API."""

import math
import re
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

import tiktoken
from openai import OpenAI

from src.config import (
    CHUNK_MAX_TOKENS,
    CHUNK_OVERLAP_TOKENS,
    OPENAI_API_KEY,
    PRUNE_DELETED,
    VECTOR_STORE_ID,
    VECTOR_STORE_NAME,
)

ATTACHED_FILENAME = re.compile(r"^article_(\d+)__([a-f0-9]{12})__(.+)\.md$")


def estimate_chunks(text: str) -> int:
    """Estimate chunks using the static overlap configured for OpenAI uploads."""
    token_count = len(tiktoken.get_encoding("cl100k_base").encode(text))
    if token_count <= CHUNK_MAX_TOKENS:
        return 1
    stride = CHUNK_MAX_TOKENS - CHUNK_OVERLAP_TOKENS
    return int(math.ceil((token_count - CHUNK_MAX_TOKENS) / float(stride))) + 1


def _field(value: Any, name: str, default: Any = None) -> Any:
    if isinstance(value, dict):
        return value.get(name, default)
    return getattr(value, name, default)


class OpenAIVectorStoreSyncer:
    """Create/reuse a vector store and synchronize article files by hash."""

    def __init__(
        self,
        client: Optional[Any] = None,
        vector_store_id: str = VECTOR_STORE_ID,
        vector_store_name: str = VECTOR_STORE_NAME,
    ) -> None:
        if client is None:
            if not OPENAI_API_KEY:
                raise ValueError("Set OPENAI_API_KEY or API_KEY before syncing.")
            client = OpenAI(api_key=OPENAI_API_KEY)
        self.client = client
        self.vector_store_id = vector_store_id
        self.vector_store_name = vector_store_name

    def _resolve_vector_store(self) -> str:
        if self.vector_store_id:
            return self.vector_store_id

        stores = self.client.vector_stores.list(limit=100)
        while True:
            data = list(_field(stores, "data", []))
            for store in data:
                if _field(store, "name") == self.vector_store_name:
                    self.vector_store_id = str(_field(store, "id"))
                    return self.vector_store_id
            if not _field(stores, "has_more", False):
                break
            if not data:
                raise RuntimeError(
                    "Vector Store listing has more pages but no entries."
                )
            stores = self.client.vector_stores.list(
                limit=100, after=_field(data[-1], "id")
            )

        created = self.client.vector_stores.create(name=self.vector_store_name)
        self.vector_store_id = str(_field(created, "id"))
        return self.vector_store_id

    def _list_attached_files(self) -> List[Any]:
        files_api = self.client.vector_stores.files
        attached = files_api.list(vector_store_id=self.vector_store_id, limit=100)
        data = list(_field(attached, "data", []))
        while _field(attached, "has_more", False):
            if not data:
                raise RuntimeError(
                    "Vector Store file listing has more pages but no entries."
                )
            attached = files_api.list(
                vector_store_id=self.vector_store_id,
                limit=100,
                after=_field(data[-1], "id"),
            )
            data.extend(_field(attached, "data", []))
        return data

    def _delete_file(self, file_id: str) -> None:
        self.client.vector_stores.files.delete(
            vector_store_id=self.vector_store_id, file_id=file_id
        )
        self.client.files.delete(file_id)

    def _upload(self, item: Dict[str, Any]) -> str:
        remote_name = "article_{0}__{1}__{2}.md".format(
            item["id"], item["content_hash"], item["filename_slug"]
        )
        with Path(item["path"]).open("rb") as source:
            uploaded = self.client.files.create(
                file=(remote_name, source), purpose="assistants"
            )
        file_id = _field(uploaded, "id")
        if not file_id:
            raise RuntimeError("OpenAI Files API returned no file ID.")

        indexed = self.client.vector_stores.files.create_and_poll(
            vector_store_id=self.vector_store_id,
            file_id=file_id,
            chunking_strategy={
                "type": "static",
                "static": {
                    "max_chunk_size_tokens": CHUNK_MAX_TOKENS,
                    "chunk_overlap_tokens": CHUNK_OVERLAP_TOKENS,
                },
            },
        )
        status = _field(indexed, "status")
        if status != "completed":
            error = _field(indexed, "last_error")
            raise RuntimeError(
                "OpenAI Vector Store indexing failed for {0}: {1}".format(
                    remote_name, _field(error, "message", status or "unknown status")
                )
            )
        return str(file_id)

    def sync(self, articles: List[Dict[str, Any]]) -> Dict[str, Any]:
        self._resolve_vector_store()
        remote_by_article: Dict[int, List[Tuple[str, str]]] = {}
        for attached in self._list_attached_files():
            file_id = _field(attached, "id") or _field(attached, "file_id")
            if not file_id:
                raise RuntimeError("OpenAI returned an attached file without an ID.")
            filename = _field(attached, "filename")
            if not filename:
                file_record = self.client.files.retrieve(file_id)
                filename = _field(file_record, "filename")
            if not filename:
                raise RuntimeError(
                    "Could not read the filename for attached file {0}.".format(
                        file_id
                    )
                )
            match = ATTACHED_FILENAME.match(str(filename))
            if match:
                remote_by_article.setdefault(int(match.group(1)), []).append(
                    (match.group(2), str(file_id))
                )

        counts = {"added": 0, "updated": 0, "skipped": 0, "deleted": 0}
        chunks_embedded = 0
        for item in articles:
            article_id = int(item["id"])
            content_hash = item["content_hash"]
            existing = remote_by_article.pop(article_id, [])
            identical = [entry for entry in existing if entry[0] == content_hash]

            if identical:
                counts["skipped"] += 1
                for obsolete in existing:
                    if obsolete not in identical:
                        self._delete_file(obsolete[1])
                        counts["deleted"] += 1
                continue

            self._upload(item)
            if existing:
                counts["updated"] += 1
                for _, old_file_id in existing:
                    self._delete_file(old_file_id)
                    counts["deleted"] += 1
            else:
                counts["added"] += 1
            chunks_embedded += estimate_chunks(item["markdown"])

        if PRUNE_DELETED:
            for stale_entries in remote_by_article.values():
                for _, stale_file_id in stale_entries:
                    self._delete_file(stale_file_id)
                    counts["deleted"] += 1

        return {
            **counts,
            "files_embedded": counts["added"] + counts["updated"],
            "chunks_embedded": chunks_embedded,
            "vector_store_id": self.vector_store_id,
        }
