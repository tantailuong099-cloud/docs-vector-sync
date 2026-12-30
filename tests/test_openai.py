from types import SimpleNamespace

import pytest

import src.openai_assistant as assistant
import src.vector_store as vector_store
from src.vector_store import OpenAIVectorStoreSyncer, estimate_chunks


class FakeFiles:
    def __init__(self, names=None):
        self.names = dict(names or {})
        self.uploaded = []
        self.deleted = []

    def retrieve(self, file_id):
        return SimpleNamespace(filename=self.names[file_id])

    def create(self, file, purpose):
        filename = file[0]
        self.uploaded.append(filename)
        file_id = "file-new-{0}".format(len(self.uploaded))
        self.names[file_id] = filename
        return SimpleNamespace(id=file_id)

    def delete(self, file_id):
        self.deleted.append(file_id)


class FakeVectorStoreFiles:
    def __init__(self, attached):
        self.attached = list(attached)
        self.deleted = []
        self.created = []

    def list(self, vector_store_id, **kwargs):
        return SimpleNamespace(data=self.attached, has_more=False)

    def create_and_poll(self, vector_store_id, file_id, chunking_strategy):
        self.created.append((file_id, chunking_strategy))
        return SimpleNamespace(status="completed")

    def delete(self, vector_store_id, file_id):
        self.deleted.append(file_id)


def test_estimate_chunks_uses_static_overlap_formula():
    encoding = __import__("tiktoken").get_encoding("cl100k_base")

    def text_with_tokens(count):
        return encoding.decode([865] * count)

    assert estimate_chunks(text_with_tokens(0)) == 1
    assert estimate_chunks(text_with_tokens(500)) == 1
    assert estimate_chunks(text_with_tokens(800)) == 1
    assert estimate_chunks(text_with_tokens(1400)) == 2
    assert estimate_chunks(text_with_tokens(2000)) == 3


def test_openai_delta_sync_adds_updates_skips_and_prunes(tmp_path, monkeypatch):
    monkeypatch.setattr(vector_store, "PRUNE_DELETED", True)
    attached = FakeVectorStoreFiles(
        [
            SimpleNamespace(
                id="file-old-update",
                filename="article_2__bbbbbbbbbbbb__changed.md",
            ),
            SimpleNamespace(
                id="file-old-skip",
                filename="article_3__cccccccccccc__same.md",
            ),
            SimpleNamespace(
                id="file-orphan",
                filename="article_4__dddddddddddd__orphan.md",
            ),
        ]
    )
    files = FakeFiles()
    stores = SimpleNamespace(
        files=attached,
        list=lambda limit: SimpleNamespace(data=[], has_more=False),
    )
    client = SimpleNamespace(
        vector_stores=stores,
        files=files,
    )
    syncer = OpenAIVectorStoreSyncer(client=client, vector_store_id="vs_test")

    articles = []
    for article_id, digest, slug in (
        (1, "aaaaaaaaaaaa", "added"),
        (2, "eeeeeeeeeeee", "changed"),
        (3, "cccccccccccc", "same"),
    ):
        path = tmp_path / (slug + ".md")
        path.write_text("# " + slug, encoding="utf-8")
        articles.append(
            {
                "id": article_id,
                "content_hash": digest,
                "filename_slug": slug,
                "markdown": "# " + slug,
                "path": path,
            }
        )

    result = syncer.sync(articles)

    assert result["added"] == 1
    assert result["updated"] == 1
    assert result["skipped"] == 1
    assert result["deleted"] == 2
    assert result["files_embedded"] == 2
    assert result["vector_store_id"] == "vs_test"
    assert len(attached.created) == 2
    assert attached.deleted == ["file-old-update", "file-orphan"]
    assert files.deleted == attached.deleted


def test_openai_assistant_calls_responses_file_search(monkeypatch):
    monkeypatch.setattr(assistant, "OPENAI_API_KEY", "test-key")
    monkeypatch.setattr(assistant, "VECTOR_STORE_ID", "vs_test")
    monkeypatch.setattr(assistant, "OPENAI_MODEL", "test-model")

    class Responses:
        def __init__(self):
            self.call = None

        def create(self, **kwargs):
            self.call = kwargs
            return SimpleNamespace(output_text="Supported answer.")

    responses = Responses()
    client = SimpleNamespace(
        vector_stores=SimpleNamespace(),
        responses=responses,
    )

    answer = assistant.generate_answer("Question", client=client)

    assert answer == "Supported answer."
    assert responses.call["model"] == "test-model"
    assert responses.call["tools"] == [
        {"type": "file_search", "vector_store_ids": ["vs_test"]}
    ]


def test_openai_assistant_requires_api_key(monkeypatch):
    monkeypatch.setattr(assistant, "OPENAI_API_KEY", "")
    with pytest.raises(assistant.OpenAIConfigurationError, match="OPENAI_API_KEY"):
        assistant.generate_answer("Question")


def test_failed_indexing_keeps_existing_remote_file(tmp_path):
    class FailedVectorStoreFiles(FakeVectorStoreFiles):
        def create_and_poll(self, vector_store_id, file_id, chunking_strategy):
            return SimpleNamespace(
                status="failed",
                last_error=SimpleNamespace(message="indexing failed"),
            )

    attached = FailedVectorStoreFiles([])
    files = FakeFiles()
    syncer = OpenAIVectorStoreSyncer(
        client=SimpleNamespace(
            vector_stores=SimpleNamespace(files=attached),
            files=files,
        ),
        vector_store_id="vs_test",
    )
    path = tmp_path / "article.md"
    path.write_text("# Article", encoding="utf-8")
    item = {
        "id": 12,
        "content_hash": "abcdef123456",
        "filename_slug": "article",
        "path": path,
    }

    with pytest.raises(RuntimeError, match="indexing failed"):
        syncer._upload(item)

    assert attached.deleted == []
    assert files.deleted == []


def test_openai_assistant_normalizes_bullets_and_fallback_citations(monkeypatch):
    monkeypatch.setattr(assistant, "OPENAI_API_KEY", "test-key")
    monkeypatch.setattr(assistant, "VECTOR_STORE_ID", "vs_test")
    monkeypatch.setattr(assistant, "OPENAI_MODEL", "test-model")

    long_reply = "\n".join(
        [
            "- Point 1",
            "  - Sub-point A",
            "- Point 2",
            "- Point 3",
            "- Point 4",
            "- Point 5",
            "- Point 6",
        ]
    )
    fake_output = [
        SimpleNamespace(
            type="file_search_call",
            results=[
                SimpleNamespace(
                    filename="article_360051014713__503931b26848__youtube.md"
                )
            ],
        )
    ]

    class Responses:
        def create(self, **kwargs):
            return SimpleNamespace(output_text=long_reply, output=fake_output)

    client = SimpleNamespace(
        vector_stores=SimpleNamespace(),
        responses=Responses(),
    )

    answer = assistant.generate_answer("Question", client=client)

    assert "Article URL: https://support.optisigns.com/hc/en-us/articles/360051014713" in answer
    assert answer.count("\n- ") + (1 if answer.startswith("- ") else 0) <= 5
