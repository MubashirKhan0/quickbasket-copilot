# Plan: Help center knowledge base (Pinecone)

- Spec: phase-2/specs/04-help-knowledge-base/spec.md

> A plan says HOW. Do not add new rules here. If a rule is missing, add it to the spec first.

## 1. Approach
Load the 20 Markdown help pages into LangChain `Document`s, split each page at `## ` headings, and split any section over 800 characters with a small overlap. Embed chunks with the configured Gemini embeddings and store them in a Pinecone index/namespace with metadata (`text`, `file`, `title`, `heading`, `source`). `HelpSearch` embeds the query with the same embeddings object and asks Pinecone for the top 3 cosine matches, applying the `MIN_SCORE` cutoff and returning clear errors on failure. `rebuild-index` ensures the index exists with the right dimension, clears the namespace, upserts all chunks with deterministic IDs and prints page/chunk counts.

## 2. Files
| File | New or changed | What it does |
|---|---|---|
| `copilot/config.py` | changed | Adds `get_embeddings()`, `get_vector_client()`, Pinecone settings helpers and `python -m copilot.config rag` check. |
| `copilot/knowledge.py` | new | Help page loading, splitting, Pinecone index building and `HelpSearch`. |
| `copilot/cli.py` | changed | Adds the `rebuild-index` command (prints pages and chunks). |
| `tests/fakes.py` | changed | Adds `fake_embeddings()` and `memory_pinecone()` (in-memory Pinecone-compatible fake client/index). |
| `tests/test_setup.py` | changed | Adds setup tests for embeddings, vector client and fakes. |
| `tests/test_knowledge.py` | new | Knowledge base tests for K1–K8. |
| `.gitignore` | changed | Keeps `db/` ignored; removes the unused Qdrant local folder entry. |
| `.env.example` | done | Pinecone settings with empty key placeholders (no Qdrant entries). |
| `phase-2/specs/04-help-knowledge-base/*` | new | This spec, plan and tasks. |

## 3. Data
Settings (`.env`):
```env
EMBEDDING_MODEL=gemini-embedding-001
EMBEDDING_DIM=768
GOOGLE_API_KEY=...
PINECONE_API_KEY=...
PINECONE_INDEX=quickbasket-help
PINECONE_NAMESPACE=quickbasket_help
PINECONE_CLOUD=aws
PINECONE_REGION=us-east-1
MIN_SCORE=0.6
```

Chunk `Document` metadata:
```json
{
  "file": "08-refund-time-limits.md",
  "title": "Refund time limits",
  "heading": "Fresh items",
  "source": "Refund time limits › Fresh items"
}
```

Pinecone vector (one per chunk):
```json
{
  "id": "08-refund-time-limits.md-fresh-items-0",
  "values": [0.012, -0.034, "..."],
  "metadata": {
    "text": "## Fresh items\nFruit, vegetables, milk, bread, eggs and yogurt: within 1 day of delivery, ...",
    "file": "08-refund-time-limits.md",
    "title": "Refund time limits",
    "heading": "Fresh items",
    "source": "Refund time limits › Fresh items"
  }
}
```

`HelpSearch.search(query)` result:
```json
{
  "found": true,
  "results": [
    {"text": "## Refund time limits ...", "source": "Refund time limits › Fresh items", "file": "08-refund-time-limits.md", "score": 0.91}
  ],
  "error": null
}
```

## 4. Functions
| Function | Input | Output | Rules |
|---|---|---|---|
| `get_embeddings()` | env settings | `GoogleGenerativeAIEmbeddings(model=EMBEDDING_MODEL, google_api_key=GOOGLE_API_KEY, output_dimensionality=EMBEDDING_DIM)`; no `task_type` | K3, P3 |
| `get_vector_client()` | env settings | `pinecone.Pinecone(api_key=PINECONE_API_KEY)` | K4, P3, G18 |
| `get_pinecone_settings()` | env settings | dict with `index`, `namespace`, `cloud`, `region` (validated non-empty, defaults `quickbasket-help`, `quickbasket_help`, `aws`, `us-east-1`) | K4, K5 |
| `check_rag()` | env settings | embeds one short test query, calls `client.has_index(index)`, returns text with embedding length and "Pinecone OK" | P3 |
| `load_help_pages(folder="data/help")` | folder path | list of `Document`s sorted by file name; metadata `file`, `title` (`# ` heading) | K1 |
| `split_pages(pages, max_chars=800)` | documents, limit | list of chunk `Document`s with metadata `file`, `title`, `heading`, `source`; split at `## `, long sections split with small overlap, every chunk `<= max_chars` | K2 |
| `build_index(client, embeddings, collection="quickbasket_help", folder="data/help")` | client, embeddings, namespace, folder | `{"pages": int, "chunks": int}`; creates index if missing, recreates on dimension mismatch, clears namespace, upserts deterministic IDs in batches | K4, K5, K3 |
| `HelpSearch(client, embeddings, collection="quickbasket_help", min_score=0.6)` | client, embeddings, namespace, cutoff | search object reading index name from settings at search time | K6, K7, K8 |
| `HelpSearch.search(query)` | text | `{"found": bool, "results": [{"text", "source", "file", "score"}], "error": str or None}`; top 3 best first, cutoff applies, errors returned not raised | K6, K7, K8 |
| `fake_embeddings()` | — | `DeterministicFakeEmbedding(size=64)` | P4 |
| `memory_pinecone()` | — | in-memory fake client implementing `has_index`, `create_index`, `describe_index`, `delete_index`, `Index(name)` with `upsert`, `query`, `delete`; optional failure switch for tests | P4 |
| CLI `rebuild-index` | `--folder` optional | calls `get_embeddings()`, `get_vector_client()`, `build_index(...)`, prints `Pages: N` and `Chunks: N`; clean error on config/network failure | K5 |

Pinecone mapping: `collection` parameter = Pinecone **namespace**; index name comes from `PINECONE_INDEX`; namespace default `quickbasket_help`. Index spec: `ServerlessSpec(cloud=PINECONE_CLOUD, region=PINECONE_REGION)`, metric `cosine`, dimension from embedding length. `build_index` waits for a newly created index to be ready before upserting.

## 5. Screens
No screens in this feature. CLI commands:
- `uv run python -m copilot.config rag`
- `uv run python -m copilot.cli rebuild-index`

## 6. Test plan
| Test name | Checks criterion | Test file |
|---|---|---|
| `test_P3a_get_embeddings_uses_settings_without_task_type` | P3-a | tests/test_setup.py |
| `test_P3b_get_vector_client_requires_pinecone_key` | P3-b | tests/test_setup.py |
| `test_P4a_fake_embeddings_are_deterministic_and_64_dims` | P4-a | tests/test_setup.py |
| `test_P5a_gitignore_ignores_db_and_has_no_qdrant_folder` | P5-a | tests/test_setup.py |
| `test_K1a_load_help_pages_returns_20_documents_with_file_and_title` | K1-a | tests/test_knowledge.py |
| `test_K2a_split_pages_splits_at_headings_with_source_metadata` | K2-a | tests/test_knowledge.py |
| `test_K2b_long_sections_are_split_under_800_chars_with_overlap` | K2-b | tests/test_knowledge.py |
| `test_K2c_page_without_headings_becomes_one_chunk` | edge case | tests/test_knowledge.py |
| `test_K3a_search_uses_the_same_embeddings_object` | K3-a | tests/test_knowledge.py |
| `test_K4a_build_index_creates_pinecone_index_when_missing` | K4-a | tests/test_knowledge.py |
| `test_K5a_build_index_reports_pages_and_chunks` | K5-a | tests/test_knowledge.py |
| `test_K5b_rebuild_twice_has_no_duplicates` | K5-b | tests/test_knowledge.py |
| `test_K5c_rebuild_recreates_index_when_dimension_changes` | K5-c | tests/test_knowledge.py |
| `test_K6a_search_returns_at_most_three_best_first` | K6-a | tests/test_knowledge.py |
| `test_K7a_search_below_cutoff_is_not_found` | K7-a | tests/test_knowledge.py |
| `test_K8a_search_handles_pinecone_failure_without_crashing` | K8-a | tests/test_knowledge.py |
| `test_K8b_search_without_index_returns_clear_error` | K8-a / edge | tests/test_knowledge.py |
| `test_K5d_rebuild_index_cli_prints_counts` | K5-a | tests/test_knowledge.py |

## 7. Risks
- Pinecone index creation is asynchronous (serverless): `build_index` polls `describe_index` until ready with a bounded wait; on timeout it raises a clear error. Tests use the fake where the index is instantly ready.
- Pinecone free-tier limits: rebuild batches upserts (100 vectors per request) to avoid request-size limits.
- Gemini free-tier rate limits: `embed_documents` is called once with all chunks (LangChain batches internally); if rate limited, the CLI shows a clear error instead of partial data.
- Namespace delete on a fresh namespace may return a "namespace not found" error; treat that specific case as already empty, re-raise other errors.
- Help page prompt injection (`20-customer-reviews.md`) is stored as plain data; Feature 8 instructions must treat search results as data only.
- Changing embedding models later requires updating `EMBEDDING_MODEL`/`EMBEDDING_DIM` and rerunning `rebuild-index`; the dimension mismatch path recreates the index automatically.
