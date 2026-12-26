from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest
from langchain_core.documents import Document
from langchain_core.embeddings import DeterministicFakeEmbedding

from copilot import cli
from copilot.knowledge import HelpSearch, build_index, load_help_pages, split_pages
from tests.fakes import fake_embeddings, memory_pinecone

HELP_DIR = Path(__file__).resolve().parent.parent / "data" / "help"
EXPECTED_CHUNKS = 53


@pytest.fixture
def pinecone_env(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("PINECONE_INDEX", "test-help")
    monkeypatch.setenv("PINECONE_NAMESPACE", "test-ns")
    monkeypatch.setenv("PINECONE_CLOUD", "aws")
    monkeypatch.setenv("PINECONE_REGION", "us-east-1")


class RecordingEmbeddings:
    """Wrap fake embeddings to record which method embedded what."""

    def __init__(self, inner: DeterministicFakeEmbedding) -> None:
        self.inner = inner
        self.document_calls: list[list[str]] = []
        self.query_calls: list[str] = []

    def embed_documents(self, texts: list[str]) -> list[list[float]]:
        self.document_calls.append(list(texts))
        return self.inner.embed_documents(texts)

    def embed_query(self, text: str) -> list[float]:
        self.query_calls.append(text)
        return self.inner.embed_query(text)


class FailingEmbeddings:
    def embed_documents(self, texts: list[str]) -> list[list[float]]:
        raise RuntimeError("embeddings unavailable")

    def embed_query(self, text: str) -> list[float]:
        raise RuntimeError("embeddings unavailable")


# ---------------------------------------------------------------------------
# K1: loading help pages
# ---------------------------------------------------------------------------

def test_K1a_load_help_pages_returns_20_documents_with_file_and_title() -> None:
    pages = load_help_pages(HELP_DIR)

    assert len(pages) == 20
    by_file = {page.metadata["file"]: page for page in pages}

    assert by_file["07-refund-policy.md"].metadata["title"] == "Refund policy"
    assert by_file["08-refund-time-limits.md"].metadata["title"] == "Refund time limits"
    assert by_file["19-aam-sawalat.md"].metadata["title"] == "Aam sawalat (FAQ in Roman Urdu)"
    assert all(page.metadata["file"].endswith(".md") for page in pages)
    assert all(page.metadata["title"] for page in pages)
    assert "Each item line can be refunded only once." in by_file["07-refund-policy.md"].page_content


# ---------------------------------------------------------------------------
# K2: splitting chunks at headings and by size
# ---------------------------------------------------------------------------

def test_K2a_split_pages_splits_at_headings_with_source_metadata() -> None:
    pages = load_help_pages(HELP_DIR)
    chunks = split_pages(pages)

    assert len(chunks) == EXPECTED_CHUNKS
    for chunk in chunks:
        metadata = chunk.metadata
        assert {"file", "title", "heading", "source"} <= set(metadata)
        assert metadata["source"] == f"{metadata['title']} › {metadata['heading']}"
        assert len(chunk.page_content) <= 800

    fresh = [
        chunk
        for chunk in chunks
        if chunk.metadata["file"] == "08-refund-time-limits.md"
        and chunk.metadata["heading"] == "Fresh items"
    ]
    assert len(fresh) == 1
    assert fresh[0].metadata["source"] == "Refund time limits › Fresh items"
    assert "milk" in fresh[0].page_content
    assert "within 1 day" in fresh[0].page_content


def test_K2b_long_sections_are_split_under_800_chars_with_overlap() -> None:
    body = " ".join(
        f"Rule {number}: fresh milk and bread can be refunded within one day of delivery."
        for number in range(1, 35)
    )
    page = Document(
        page_content=f"# Long page\n\n## Long section\n{body}",
        metadata={"file": "long.md", "title": "Long page"},
    )

    chunks = split_pages([page], max_chars=800)

    assert len(chunks) >= 2
    assert all(len(chunk.page_content) <= 800 for chunk in chunks)
    assert all(chunk.metadata["heading"] == "Long section" for chunk in chunks)
    assert all(chunk.metadata["source"] == "Long page › Long section" for chunk in chunks)
    overlap_found = any(
        chunks[index].page_content[-30:] in chunks[index + 1].page_content
        for index in range(len(chunks) - 1)
    )
    assert overlap_found


def test_K2c_page_without_headings_becomes_one_chunk() -> None:
    page = Document(
        page_content="# Only title\nJust a short paragraph without sections.",
        metadata={"file": "plain.md", "title": "Only title"},
    )

    chunks = split_pages([page])

    assert len(chunks) == 1
    assert chunks[0].metadata["heading"] == "Only title"
    assert chunks[0].metadata["source"] == "Only title"
    assert "short paragraph" in chunks[0].page_content


def test_K2d_heading_without_body_still_produces_a_chunk() -> None:
    page = Document(
        page_content="# Empty section page\n\n## Contact us\n\n## Hours\n9 AM to 9 PM.",
        metadata={"file": "empty.md", "title": "Empty section page"},
    )

    chunks = split_pages([page])
    headings = [chunk.metadata["heading"] for chunk in chunks]

    assert headings == ["Contact us", "Hours"]
    assert chunks[0].metadata["source"] == "Empty section page › Contact us"


# ---------------------------------------------------------------------------
# K3, K4, K5: indexing into Pinecone
# ---------------------------------------------------------------------------

def test_K3a_search_uses_the_same_embeddings_object(
    pinecone_env: None,
) -> None:
    client = memory_pinecone()
    embeddings = RecordingEmbeddings(fake_embeddings())

    build_index(client, embeddings, collection="test-ns", folder=HELP_DIR)
    search = HelpSearch(client, embeddings, collection="test-ns", min_score=0.0)
    search.search("delivery fee")

    assert embeddings.query_calls == ["delivery fee"]
    embedded_texts = [
        text for batch in embeddings.document_calls for text in batch
    ]
    assert len(embedded_texts) == EXPECTED_CHUNKS


def test_K4a_build_index_creates_pinecone_index_when_missing(
    pinecone_env: None,
) -> None:
    client = memory_pinecone()

    assert client.has_index("test-help") is False
    result = build_index(client, fake_embeddings(), collection="test-ns", folder=HELP_DIR)

    assert result == {"pages": 20, "chunks": EXPECTED_CHUNKS}
    assert client.has_index("test-help") is True
    info = client.describe_index("test-help")
    assert info.dimension == 64
    assert client.created[0]["name"] == "test-help"
    assert client.created[0]["dimension"] == 64
    assert client.created[0]["metric"] == "cosine"
    assert client.created[0]["spec"] is not None
    index = client.Index("test-help")
    assert len(index.namespaces["test-ns"]) == EXPECTED_CHUNKS


def test_K5a_build_index_stores_chunk_text_and_metadata(
    pinecone_env: None,
) -> None:
    client = memory_pinecone()

    build_index(client, fake_embeddings(), collection="test-ns", folder=HELP_DIR)

    index = client.Index("test-help")
    stored = list(index.namespaces["test-ns"].values())
    assert len(stored) == EXPECTED_CHUNKS
    fresh = [
        vector
        for vector in stored
        if vector["metadata"]["source"] == "Refund time limits › Fresh items"
    ]
    assert len(fresh) == 1
    metadata = fresh[0]["metadata"]
    assert metadata["file"] == "08-refund-time-limits.md"
    assert metadata["title"] == "Refund time limits"
    assert metadata["heading"] == "Fresh items"
    assert "milk" in metadata["text"]
    assert len(fresh[0]["values"]) == 64


def test_K5b_rebuild_twice_has_no_duplicates(pinecone_env: None) -> None:
    client = memory_pinecone()
    embeddings = fake_embeddings()

    first = build_index(client, embeddings, collection="test-ns", folder=HELP_DIR)
    second = build_index(client, embeddings, collection="test-ns", folder=HELP_DIR)

    assert first == second == {"pages": 20, "chunks": EXPECTED_CHUNKS}
    index = client.Index("test-help")
    assert len(index.namespaces["test-ns"]) == EXPECTED_CHUNKS


def test_K5c_rebuild_recreates_index_when_dimension_changes(
    pinecone_env: None,
) -> None:
    client = memory_pinecone()
    build_index(client, fake_embeddings(), collection="test-ns", folder=HELP_DIR)
    assert client.describe_index("test-help").dimension == 64

    result = build_index(
        client,
        DeterministicFakeEmbedding(size=32),
        collection="test-ns",
        folder=HELP_DIR,
    )

    assert result == {"pages": 20, "chunks": EXPECTED_CHUNKS}
    assert "test-help" in client.deleted
    assert client.describe_index("test-help").dimension == 32
    index = client.Index("test-help")
    stored = list(index.namespaces["test-ns"].values())
    assert len(stored) == EXPECTED_CHUNKS
    assert all(len(vector["values"]) == 32 for vector in stored)


def test_K5d_empty_help_folder_returns_zero_counts(
    pinecone_env: None, tmp_path: Path
) -> None:
    client = memory_pinecone()

    result = build_index(client, fake_embeddings(), collection="test-ns", folder=tmp_path)

    assert result == {"pages": 0, "chunks": 0}
    assert client.has_index("test-help") is False


# ---------------------------------------------------------------------------
# K6, K7, K8: searching the help center
# ---------------------------------------------------------------------------

def test_K6a_search_returns_at_most_three_best_first(pinecone_env: None) -> None:
    client = memory_pinecone()
    embeddings = fake_embeddings()
    build_index(client, embeddings, collection="test-ns", folder=HELP_DIR)
    chunks = split_pages(load_help_pages(HELP_DIR))
    target = next(
        chunk
        for chunk in chunks
        if chunk.metadata["source"] == "Delivery times and fees › Delivery fee"
    )

    search = HelpSearch(client, embeddings, collection="test-ns", min_score=0.0)
    result = search.search(target.page_content)

    assert result["found"] is True
    assert result["error"] is None
    results = result["results"]
    assert 1 <= len(results) <= 3
    assert all(set(item) == {"text", "source", "file", "score"} for item in results)
    scores = [item["score"] for item in results]
    assert scores == sorted(scores, reverse=True)
    assert results[0]["file"] == "03-delivery-times-and-fees.md"
    assert results[0]["source"] == "Delivery times and fees › Delivery fee"
    assert results[0]["text"] == target.page_content
    assert results[0]["score"] >= 0.999


def test_K7a_search_below_cutoff_is_not_found(pinecone_env: None) -> None:
    client = memory_pinecone()
    embeddings = fake_embeddings()
    build_index(client, embeddings, collection="test-ns", folder=HELP_DIR)

    search = HelpSearch(client, embeddings, collection="test-ns", min_score=0.99)
    result = search.search("zzz qqq completely unrelated topic xyz")

    assert result == {"found": False, "results": [], "error": None}


def test_K8a_search_handles_pinecone_failure_without_crashing(
    pinecone_env: None,
) -> None:
    client = memory_pinecone()
    embeddings = fake_embeddings()
    build_index(client, embeddings, collection="test-ns", folder=HELP_DIR)
    client.fail_with = "Pinecone is down"

    search = HelpSearch(client, embeddings, collection="test-ns", min_score=0.0)
    result = search.search("delivery fee")

    assert result["found"] is False
    assert result["results"] == []
    assert isinstance(result["error"], str) and result["error"]
    assert "unavailable" in result["error"].lower()


def test_K8b_search_without_index_returns_clear_error(pinecone_env: None) -> None:
    client = memory_pinecone()
    search = HelpSearch(client, fake_embeddings(), collection="test-ns", min_score=0.0)

    result = search.search("delivery fee")

    assert result["found"] is False
    assert result["results"] == []
    assert isinstance(result["error"], str) and result["error"]
    assert "rebuild-index" in result["error"]


def test_K8c_search_handles_embedding_failure_without_crashing(
    pinecone_env: None,
) -> None:
    client = memory_pinecone()
    client.create_index(name="test-help", dimension=64)
    search = HelpSearch(client, FailingEmbeddings(), collection="test-ns", min_score=0.0)

    result = search.search("delivery fee")

    assert result["found"] is False
    assert result["results"] == []
    assert isinstance(result["error"], str) and "unavailable" in result["error"].lower()


# ---------------------------------------------------------------------------
# K5: rebuild-index CLI command
# ---------------------------------------------------------------------------

def test_K5e_rebuild_index_cli_prints_counts(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str], pinecone_env: None
) -> None:
    client = memory_pinecone()
    monkeypatch.setattr(cli, "get_embeddings", fake_embeddings)
    monkeypatch.setattr(cli, "get_vector_client", lambda: client)

    exit_code = cli.main(["rebuild-index"])
    output = capsys.readouterr().out

    assert exit_code == 0
    assert "Pages: 20" in output
    assert f"Chunks: {EXPECTED_CHUNKS}" in output
    assert client.has_index("test-help") is True
    index = client.Index("test-help")
    assert len(index.namespaces["test-ns"]) == EXPECTED_CHUNKS


def test_K5f_rebuild_index_cli_reports_config_error(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    def fail_config() -> Any:
        raise RuntimeError("GOOGLE_API_KEY is missing. Set it in .env.")

    monkeypatch.setattr(cli, "get_embeddings", fail_config)

    exit_code = cli.main(["rebuild-index"])
    output = capsys.readouterr().out

    assert exit_code == 1
    assert "Configuration error" in output
    assert "GOOGLE_API_KEY" in output
