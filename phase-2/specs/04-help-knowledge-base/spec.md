# Spec: Help center knowledge base (RAG)

- Feature: 04 Help center knowledge base (Phase 2) — Pinecone vector store
- Status: Checked
<!-- Draft = being written. Checked = you checked it against the brief. Done = merged. -->

> A spec says WHAT and WHY. Do not write code, file names or libraries here.

## 1. Goal
Customers must get policy and help answers only from the QuickBasket help center. We load the 20 help pages, split them into small searchable chunks, store their embeddings in Pinecone, and search the 3 best matching chunks for each customer question. Staff keep using the existing staff copilot and its Phase 1 policy file.

## 2. User stories
- As a customer, I want answers to delivery, refund, payment and product-care questions from the official help center, so that I can trust the answer and see its source.
- As the customer assistant, I want a search tool that returns the best help chunks with sources and scores, so that I can answer using only help center content.
- As the store owner, I want a rebuild command that refreshes the search index after help pages change, so that old and duplicate chunks do not pile up.
- As a developer, I want the assistant to say "not found" when the help center cannot answer, so that it never guesses or uses weak matches.

## 3. Rules
- K1: The help pages in `data/help/` are the only source for help answers. Each page is a Markdown file with a title and sections.
- K2: Pages are split into chunks at their headings. Long sections are split again into chunks of at most 800 characters, with a small overlap. Every chunk remembers its page file, page title and section heading.
- K3: Every chunk is turned into an embedding with the embedding model named in the settings. Searches use the same model.
- K4 (Pinecone change, user-approved): The chunks and their embeddings are stored in a Pinecone index and namespace named in the settings. Qdrant is not used in Phase 2.
- K5: A rebuild command deletes the old stored chunks (or recreates a mismatched index), stores every chunk again and prints the number of pages and chunks. Running it twice gives the same numbers (no duplicates).
- K6: Searching the help center gives the 3 best chunks, best first, each with its text, its source (like `Refund policy › Fresh items`) and its score.
- K7: When even the best chunk scores below the cutoff in the settings, the search says "not found" instead of giving weak results.
- K8: If the help center cannot be reached, the search says so clearly. It never crashes.
- P3: Settings drive the embedding model and the vector client. A check command prints the length of one embedding and confirms Pinecone is reachable.
- P4: Offline tests use deterministic fake embeddings and an in-memory Pinecone-compatible fake; real Gemini and Pinecone are never called by tests.

## 4. Acceptance criteria
- K1-a: Given `data/help/`, when help pages are loaded, then there are 20 documents, one per `.md` file, each with metadata `file` (e.g. `07-refund-policy.md`) and `title` (the page's `# ` heading).
- K2-a: Given the loaded pages, when they are split, then chunks are grouped under their `## ` headings and each chunk carries `file`, `title`, `heading` and `source` = `"Title › Heading"` (e.g. `"Refund policy › Fresh items"`).
- K2-b: Given a section longer than 800 characters, when it is split, then every resulting chunk is at most 800 characters and adjacent chunks share a small overlap of text.
- K3-a: Given a query, when the search runs, then the query is embedded with the same embeddings object that embedded the stored chunks.
- K4-a: Given Pinecone settings (API key, index name, namespace, cloud, region), when the vector client is created, then it uses those settings and no Qdrant client is created.
- K5-a: Given the help pages and a vector store, when the rebuild runs for the first time, then it returns `{"pages": 20, "chunks": 53}` (counts depend on the supplied pages), stores every chunk and creates the index if missing.
- K5-b: Given an already indexed help center, when the rebuild runs a second time, then it still reports the same page and chunk counts and the stored chunk count is unchanged (no duplicates).
- K5-c: Given an index created with a different embedding size, when the rebuild runs with the new embedding size, then the index is recreated with the new size and stores all chunks.
- K6-a: Given a stored chunk, when its exact text is searched with a low cutoff, then the result contains at most 3 items, best score first, and the top item has `text`, `source`, `file` and `score` near 1.
- K7-a: Given a query whose best score is below the configured cutoff, when the search runs, then `found` is `False` and `results` is empty.
- K8-a: Given Pinecone raises an error or the index does not exist, when the search runs, then it returns `found: False`, an empty result list and a clear non-empty `error`, without raising an exception.
- P3-a: Given embedding settings, when the embeddings object is created, then the configured model, dimension and Gemini key are used and `task_type` is not set.
- P3-b: Given `PINECONE_API_KEY`, when the vector client is created, then a Pinecone client with that key is returned; a missing key raises a clear error naming the setting and not leaking any secret.
- P4-a: Given the fake embeddings helper, when the same text is embedded twice, then the numbers match; different texts give different numbers; size is 64.
- P5-a: Given `.gitignore`, when Git checks local data, then `db/` is ignored and no Qdrant data folder setting remains.

## 5. Edge cases
- A page with no `## ` headings becomes one chunk under its page title.
- A page whose file cannot be decoded as UTF-8 raises a clear error naming the file.
- An empty or missing help folder returns zero pages and zero chunks without calling the model.
- A section with a heading but no body still produces a chunk with the heading text.
- Pinecone index is missing during search: tell the user to run the rebuild command; do not crash.
- Pinecone or embedding call fails during search: return `found: False` with a clear error message.
- Rebuild when the namespace is empty or does not exist yet must not fail.
- Embedding dimension changes later: rebuild detects the mismatch, recreates the Pinecone index and waits until it is ready before upserting.

## 6. Not included
- Qdrant vector store (replaced by Pinecone per user decision).
- `langchain-community` and FastEmbed backup embeddings (not installed; only Gemini embeddings for now).
- The customer agent, API endpoints, tickets, handover, web chat and evals (Features 5 to 8).
- Uploading or editing help pages from a website.
- Hybrid/keyword search (bonus).

## 7. Questions and client answers
| Question | Client's answer |
|---|---|
| Which vector store should Phase 2 use? | Pinecone instead of Qdrant — the whole Phase 2 shifts to Pinecone, including tests and settings (user decision, 2026-12-23). Original supplied brief/tech requirements stay as reference; this spec records the Pinecone contract. |
| Which embedding model? | Gemini `gemini-embedding-001` with `EMBEDDING_DIM=768` (default). |
| Should the rebuild command create the Pinecone index if missing? | Yes — default index `quickbasket-help`, namespace `quickbasket_help`, cloud `aws`, region `us-east-1` (all from settings). |
| How are offline tests run without Pinecone? | An in-memory Pinecone-compatible fake in `tests/fakes.py`; no network calls in tests. |

## 8. Change log
- v1 (2026-12-23): first version, Pinecone contract after user-approved shift from Qdrant.
