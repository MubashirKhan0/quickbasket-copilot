# Tasks: Help center knowledge base (Pinecone)

- Plan: phase-2/specs/04-help-knowledge-base/plan.md

> Each task takes 30 minutes or less. Write tests before code. Tick [x] only when the check passes.

- [x] 1 (P2–P5): Add Pinecone/text-splitter packages, Pinecone env settings, remove Qdrant ignore entry | Files: `pyproject.toml`, `uv.lock`, `.env.example`, `.gitignore` | Done when: packages import and settings are documented.
- [x] 2 (P4): Add offline helpers `fake_embeddings()` and `memory_pinecone()` with tests | Files: `tests/fakes.py`, `tests/test_setup.py` | Done when: setup tests for P3/P4/P5 pass offline.
- [x] 3 (P3, K4): Add `get_embeddings()`, `get_vector_client()`, Pinecone settings helpers and `rag` check to config | Files: `copilot/config.py` | Done when: setup tests pass and `python -m copilot.config rag` prints embedding length + "Pinecone OK".
- [x] 4 (K1, K2): Write failing tests for page loading and splitting, then implement `copilot/knowledge.py` load/split functions | Files: `tests/test_knowledge.py`, `copilot/knowledge.py` | Done when: K1/K2 tests pass.
- [x] 5 (K4, K5): Write failing tests for index build, idempotent rebuild and dimension change, then implement `build_index` | Files: `tests/test_knowledge.py`, `copilot/knowledge.py` | Done when: K4/K5 tests pass with `memory_pinecone()`.
- [x] 6 (K6, K7, K8): Write failing tests for search results, cutoff and failures, then implement `HelpSearch` | Files: `tests/test_knowledge.py`, `copilot/knowledge.py` | Done when: K6/K7/K8 tests pass.
- [x] 7 (K5): Add `rebuild-index` CLI command with test | Files: `copilot/cli.py`, `tests/test_knowledge.py` | Done when: CLI test passes and command prints pages/chunks.
- [x] 8 (P7): Run full test suite and live check (`config rag`, `rebuild-index` twice) | Done when: all tests are green and live Pinecone index has 53 chunks without duplicates.
- [ ] Last: after merge, set the spec status to Done | Done when: feature branch is merged and spec status is Done.
