from __future__ import annotations

import time
from pathlib import Path
from typing import Any

from langchain_core.documents import Document
from langchain_text_splitters import RecursiveCharacterTextSplitter
from pinecone import ServerlessSpec

from copilot import config as config_module

DEFAULT_HELP_FOLDER = "data/help"
DEFAULT_COLLECTION = "quickbasket_help"
DEFAULT_MAX_CHARS = 800
SMALL_OVERLAP_CHARS = 80
UPSERT_BATCH_SIZE = 100
INDEX_READY_TIMEOUT_SECONDS = 180
INDEX_READY_POLL_SECONDS = 2.0
MAX_SEARCH_RESULTS = 3
SOURCE_SEPARATOR = " › "
HELP_UNAVAILABLE_ERROR = (
    "Help center is unavailable right now. Please try again or create a ticket."
)


def _read_title(text: str, fallback: str) -> str:
    for line in text.splitlines():
        stripped = line.strip()
        if stripped.startswith("# ") and not stripped.startswith("## "):
            title = stripped[2:].strip()
            if title:
                return title
    return fallback


def load_help_pages(folder: str | Path = DEFAULT_HELP_FOLDER) -> list[Document]:
    """Load every Markdown help page as one Document with file and title metadata."""
    folder_path = Path(folder)
    if not folder_path.is_dir():
        return []
    pages: list[Document] = []
    for path in sorted(folder_path.glob("*.md")):
        try:
            text = path.read_text(encoding="utf-8")
        except UnicodeDecodeError as exc:
            raise ValueError(f"Help page is not valid UTF-8: {path.name}") from exc
        title = _read_title(text, path.stem)
        pages.append(
            Document(
                page_content=text.strip(),
                metadata={"file": path.name, "title": title},
            )
        )
    return pages


def _page_sections(page: Document) -> list[tuple[str, str]]:
    """Return (heading, body) pairs split at level-2 Markdown headings."""
    title = str(page.metadata.get("title") or "").strip()
    sections: list[tuple[str, list[str]]] = []
    preamble: list[str] = []
    current_heading: str | None = None
    current_lines: list[str] = []
    for raw_line in page.page_content.splitlines():
        stripped = raw_line.strip()
        if stripped.startswith("## "):
            if current_heading is not None:
                sections.append((current_heading, current_lines))
            current_heading = stripped[3:].strip()
            current_lines = []
        elif current_heading is None:
            if not stripped.startswith("# "):
                preamble.append(raw_line)
        else:
            current_lines.append(raw_line)
    if current_heading is not None:
        sections.append((current_heading, current_lines))
    preamble_text = "\n".join(preamble).strip()
    if preamble_text:
        sections.insert(0, (title, preamble_text.splitlines()))
    if not sections:
        sections = [(title, [])]
    return [
        (heading, "\n".join(body_lines).strip())
        for heading, body_lines in sections
    ]


def _split_section_text(
    file_name: str,
    title: str,
    heading: str,
    source: str,
    prefix: str,
    body: str,
    max_chars: int,
) -> list[Document]:
    metadata = {
        "file": file_name,
        "title": title,
        "heading": heading,
        "source": source,
    }
    full_text = f"{prefix}{body}".strip()
    if len(full_text) <= max_chars:
        return [Document(page_content=full_text, metadata=metadata)]

    effective_prefix = prefix
    if len(effective_prefix) + SMALL_OVERLAP_CHARS + 20 > max_chars:
        effective_prefix = ""
    chunk_size = max_chars - len(effective_prefix)
    overlap = min(SMALL_OVERLAP_CHARS, max(1, chunk_size // 10))
    if overlap >= chunk_size:
        overlap = max(0, chunk_size - 1)
    splitter = RecursiveCharacterTextSplitter(
        chunk_size=chunk_size,
        chunk_overlap=overlap,
        length_function=len,
        separators=["\n\n", "\n", ". ", " ", ""],
    )
    chunks: list[Document] = []
    for piece in splitter.split_text(body):
        text = f"{effective_prefix}{piece}".strip()
        if not text:
            continue
        chunks.append(Document(page_content=text[:max_chars], metadata=dict(metadata)))
    return chunks


def split_pages(pages: list[Document], max_chars: int = DEFAULT_MAX_CHARS) -> list[Document]:
    """Split pages at ## headings, then by size with a small overlap."""
    if max_chars <= 0:
        raise ValueError("max_chars must be greater than zero.")
    chunks: list[Document] = []
    for page in pages:
        file_name = str(page.metadata.get("file") or "")
        title = str(page.metadata.get("title") or file_name).strip()
        for heading, body in _page_sections(page):
            clean_heading = heading.strip() or title
            if clean_heading == title:
                source = title
                prefix = ""
            else:
                source = f"{title}{SOURCE_SEPARATOR}{clean_heading}"
                prefix = f"## {clean_heading}\n"
            chunks.extend(
                _split_section_text(
                    file_name=file_name,
                    title=title,
                    heading=clean_heading,
                    source=source,
                    prefix=prefix,
                    body=body,
                    max_chars=max_chars,
                )
            )
    return chunks


def _field(obj: Any, key: str, default: Any = None) -> Any:
    if isinstance(obj, dict):
        return obj.get(key, default)
    return getattr(obj, key, default)


def _index_ready(info: Any) -> bool:
    status = _field(info, "status")
    if status is None:
        return True
    ready = _field(status, "ready")
    if ready is not None:
        return bool(ready)
    state = _field(status, "state")
    return str(state).lower() == "ready"


def _wait_until_ready(
    client: Any,
    index_name: str,
    timeout: float = INDEX_READY_TIMEOUT_SECONDS,
    poll: float = INDEX_READY_POLL_SECONDS,
) -> None:
    deadline = time.monotonic() + timeout
    while True:
        if _index_ready(client.describe_index(index_name)):
            return
        if time.monotonic() >= deadline:
            raise RuntimeError(
                f"Pinecone index '{index_name}' is not ready yet. Try the rebuild again shortly."
            )
        time.sleep(poll)


def _ensure_index(
    client: Any,
    index_name: str,
    dimension: int,
    cloud: str,
    region: str,
) -> Any:
    exists = bool(client.has_index(index_name))
    if exists:
        info = client.describe_index(index_name)
        existing_dimension = _field(info, "dimension")
        if existing_dimension is not None and int(existing_dimension) != dimension:
            client.delete_index(index_name)
            exists = False
    if not exists:
        spec = ServerlessSpec(cloud=cloud, region=region)
        client.create_index(
            name=index_name,
            dimension=dimension,
            metric="cosine",
            spec=spec,
        )
    _wait_until_ready(client, index_name)
    return client.Index(index_name)


def _clear_namespace(index: Any, namespace: str) -> None:
    try:
        index.delete(delete_all=True, namespace=namespace)
    except Exception as exc:
        message = str(exc).lower()
        if "namespace" in message and ("not found" in message or "404" in message):
            return
        raise


def build_index(
    client: Any,
    embeddings: Any,
    collection: str = DEFAULT_COLLECTION,
    folder: str | Path = DEFAULT_HELP_FOLDER,
) -> dict[str, int]:
    """Rebuild the Pinecone help index for one namespace and return page/chunk counts."""
    pages = load_help_pages(folder)
    chunks = split_pages(pages)
    if not chunks:
        return {"pages": len(pages), "chunks": 0}

    vectors = embeddings.embed_documents([chunk.page_content for chunk in chunks])
    if len(vectors) != len(chunks):
        raise RuntimeError("Embedding model returned an unexpected number of vectors.")
    dimension = len(vectors[0])
    if dimension <= 0:
        raise RuntimeError("Embedding model returned an empty vector.")

    settings = config_module.get_pinecone_settings()
    index = _ensure_index(
        client=client,
        index_name=settings["index"],
        dimension=dimension,
        cloud=settings["cloud"],
        region=settings["region"],
    )
    _clear_namespace(index, collection)

    payload: list[dict[str, Any]] = []
    per_file_counter: dict[str, int] = {}
    for chunk, vector in zip(chunks, vectors):
        file_name = str(chunk.metadata.get("file") or "page")
        position = per_file_counter.get(file_name, 0)
        per_file_counter[file_name] = position + 1
        metadata = {
            "text": chunk.page_content,
            "file": file_name,
            "title": str(chunk.metadata.get("title") or ""),
            "heading": str(chunk.metadata.get("heading") or ""),
            "source": str(chunk.metadata.get("source") or ""),
        }
        payload.append(
            {
                "id": f"{file_name}-{position}",
                "values": [float(value) for value in vector],
                "metadata": metadata,
            }
        )

    for start in range(0, len(payload), UPSERT_BATCH_SIZE):
        index.upsert(
            vectors=payload[start : start + UPSERT_BATCH_SIZE],
            namespace=collection,
        )
    return {"pages": len(pages), "chunks": len(chunks)}


class HelpSearch:
    """Search Pinecone for the best help center chunks."""

    def __init__(
        self,
        client: Any,
        embeddings: Any,
        collection: str = DEFAULT_COLLECTION,
        min_score: float = 0.6,
    ) -> None:
        self.client = client
        self.embeddings = embeddings
        self.collection = collection
        self.min_score = float(min_score)

    def search(self, query: str) -> dict[str, Any]:
        """Return the top help chunks or a clear not-found/error answer."""
        try:
            index_name = config_module.get_pinecone_settings()["index"]
            if not self.client.has_index(index_name):
                return {
                    "found": False,
                    "results": [],
                    "error": (
                        "Help index is not built yet. "
                        "Run the rebuild-index command to create it."
                    ),
                }
            index = self.client.Index(index_name)
            vector = self.embeddings.embed_query(query)
            response = index.query(
                vector=vector,
                top_k=MAX_SEARCH_RESULTS,
                include_metadata=True,
                namespace=self.collection,
            )
            matches = _field(response, "matches", []) or []
            results: list[dict[str, Any]] = []
            for match in matches[:MAX_SEARCH_RESULTS]:
                score = float(_field(match, "score", 0.0) or 0.0)
                if score < self.min_score:
                    continue
                metadata = _field(match, "metadata", {}) or {}
                if not isinstance(metadata, dict):
                    metadata = {}
                results.append(
                    {
                        "text": str(_field(metadata, "text", "") or ""),
                        "source": str(_field(metadata, "source", "") or ""),
                        "file": str(_field(metadata, "file", "") or ""),
                        "score": score,
                    }
                )
            results.sort(key=lambda item: item["score"], reverse=True)
            return {"found": bool(results), "results": results, "error": None}
        except Exception:
            return {"found": False, "results": [], "error": HELP_UNAVAILABLE_ERROR}
