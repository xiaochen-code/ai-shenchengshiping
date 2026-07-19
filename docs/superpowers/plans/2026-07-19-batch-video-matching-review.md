# Batch Video Matching and Review Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Parse standard and free-form video briefs into persisted batch items, match every item to a concrete SKU using SQL/Qdrant/rules/LLM evidence review, and provide a manual review UI without creating video runs.

**Architecture:** SQLite remains the source of truth. Deterministic SKU/alias lookup runs first; Qdrant only returns candidate IDs, hard attribute conflicts remove unsafe candidates, and an injected evidence reviewer ranks the remaining candidates. Batch and review records retain source excerpts so every decision is auditable.

**Tech Stack:** Python 3.12, FastAPI, Pydantic 2, SQLite, python-docx, openpyxl, qdrant-client, OpenAI Responses/Embeddings, pytest, Ruff.

## Global Constraints

- Preserve the current 15-second, 10-stage single-video workflow and every Phase-1 catalog contract.
- A batch contains at most 200 video brief items; product catalog imports retain their separate 2000-row limit.
- SQL is the only product source of truth; Qdrant stores rebuildable retrieval records only.
- Exact SKU/alias matches with no hard conflict score `1.0` and must not call Qdrant or the LLM.
- Explicit brand, model, color, or specification conflicts forbid automatic approval.
- Semantic score weights are Qdrant `0.45`, attribute agreement `0.35`, and LLM evidence `0.20`.
- Scores `>=0.90` are `matched_auto`; scores `>=0.65` and `<0.90` are `review_required`; lower scores are `unmatched`.
- LLM output is schema-validated, compares at most five SQL-backed candidates, and never writes product facts.
- `.docx`, `.xlsx`, and `.csv` are accepted; `.doc`, `.xls`, macros, and files over 20 MB are rejected.
- Tests use fake embeddings, fake Qdrant, and fake LLM review; no public network or paid model call is allowed.

---

## File Structure

**Create**

- `src/video_director/batches.py` — normalized brief, candidate, decision, and review models.
- `src/video_director/batch_files.py` — standard CSV/XLSX and free-form DOCX/XLSX extraction with source evidence.
- `src/video_director/batch_repos.py` — batch/item/review persistence and legal review updates.
- `src/video_director/product_index.py` — embedding and Qdrant protocols, payload construction, rebuild/sync adapter.
- `src/video_director/product_matcher.py` — exact lookup, candidate hydration, hard rules, scoring, classification.
- `src/video_director/batch_service.py` — file parse, item persistence, matching, and counter orchestration.
- `src/video_director/templates/batch_new.html` — batch upload page.
- `src/video_director/templates/batch_review.html` — auditable matching review table and candidate selection.
- `tests/unit/test_batch_schema.py`, `tests/unit/test_batch_files.py`, `tests/unit/test_product_index.py`, `tests/unit/test_product_matcher.py`.
- `tests/integration/test_batch_service.py`, `tests/integration/test_batch_review_web.py`.

**Modify**

- `pyproject.toml`, `.env.example`, `src/video_director/config.py`, `src/video_director/models.py`.
- `src/video_director/schema.sql`, `src/video_director/db.py`, `src/video_director/repos.py`, `src/video_director/providers/openai_provider.py`.
- `src/video_director/web.py`, `src/video_director/templates/base.html`, `src/video_director/static/app.css`, `README.md`.

---

### Task 1: Persist Batch Briefs and Review Decisions

**Files:** Create `src/video_director/batches.py`, `src/video_director/batch_repos.py`, `tests/unit/test_batch_schema.py`; modify `src/video_director/schema.sql`, `src/video_director/db.py`.

**Interfaces:** Produces `BatchRepository.create(source_name, source_sha256, import_type) -> str`, `add_item(batch_id, brief) -> str`, `save_match(item_id, decision) -> None`, `review(item_id, product_id, reviewer, reason) -> None`.

- [ ] **Step 1: Write failing tests** that migrate twice, create a batch/item, reject a second item with the same `(batch_id, source_locator, content_sha256)`, and record a manual product choice with reviewer and reason.
- [ ] **Step 2: Run** `PYTHONPATH=src .venv/bin/pytest tests/unit/test_batch_schema.py -q`; expect missing `batches`/`batch_items` tables.
- [ ] **Step 3: Add models** `NormalizedBrief(source_locator: str, source_excerpt: str, raw_fields: dict[str, object], sku: str='', product_name: str='', brand: str='', model_number: str='', color: str='', specifications: dict[str,str]={}, creative_request: str='')`, `MatchCandidate(product_id: str, sku: str|None, score: float, conflicts: list[str], evidence: list[str])`, and `MatchDecision(status: Literal['matched_auto','review_required','unmatched'], product_id: str|None, score: float, reason: str, candidates: list[MatchCandidate])` with `extra='forbid'`.
- [ ] **Step 4: Add schema** for `batches(id,source_name,source_sha256,import_type,status,total_items,matched_auto_count,review_required_count,unmatched_count,invalid_count,created_at,updated_at)`, `batch_items(id,batch_id,source_locator,source_excerpt,raw_fields_json,normalized_json,content_sha256,parse_status,match_status,product_id,candidates_json,match_score,match_reason,reviewed_by,review_reason,reviewed_at,created_at,updated_at,UNIQUE(batch_id,source_locator,content_sha256))`, plus indexes on `(batch_id,match_status)` and `product_id`.
- [ ] **Step 5: Implement repository transactions** with JSON serialized using `ensure_ascii=False, sort_keys=True`; `review()` must verify the chosen product exists and set `match_status='ready'` while retaining candidates.
- [ ] **Step 6: Run** `PYTHONPATH=src .venv/bin/pytest tests/unit/test_batch_schema.py tests/unit/test_catalog_schema.py -q && .venv/bin/ruff check src tests`; expect pass.
- [ ] **Step 7: Commit** only schema, models, repository, and tests with `feat: persist batch matching reviews`.

### Task 2: Parse Standard and Free-Form Brief Files

**Files:** Create `src/video_director/batch_files.py`, `tests/unit/test_batch_files.py`; modify `pyproject.toml`, `src/video_director/config.py`, `.env.example`.

**Interfaces:** Produces `extract_brief_chunks(filename: str, payload: bytes, max_bytes: int) -> list[SourceChunk]` and `parse_standard_briefs(filename: str, payload: bytes, max_bytes: int, max_items: int) -> tuple[list[NormalizedBrief], list[BatchParseIssue]]`.

- [ ] **Step 1: Write failing tests** for UTF-8 CSV deterministic mapping, XLSX headers, DOCX paragraph/table source locators, invalid extension, 20 MB bound, and the 200-item ceiling.
- [ ] **Step 2: Run** `PYTHONPATH=src .venv/bin/pytest tests/unit/test_batch_files.py -q`; expect missing module/dependency.
- [ ] **Step 3: Add** `python-docx>=1.2,<2` and settings `batch_document_max_bytes=20971520`, `batch_max_items=200`, `batch_parse_max_retries=2`; document matching environment variables.
- [ ] **Step 4: Implement deterministic standard headers** `任务编号,SKU,产品名称,品牌,型号,颜色,规格JSON,场景,钩子,卖点,镜头或对白要求,图片,备注`; isolate row validation errors and preserve the full row in `raw_fields`.
- [ ] **Step 5: Implement free-form extraction**: DOCX paragraphs use `paragraph:<index>`, table rows use `table:<table>:row:<row>`, and non-standard XLSX rows use `sheet:<title>:row:<row>`; blank chunks are omitted and no LLM is called here.
- [ ] **Step 6: Run** focused tests and Ruff; expect pass without network.
- [ ] **Step 7: Commit** with `feat: parse batch video briefs`.

### Task 3: Add Structured Free-Form Parsing

**Files:** Modify `src/video_director/models.py`, `src/video_director/providers/openai_provider.py`; create `src/video_director/brief_parser.py`, `tests/unit/test_brief_parser.py`.

**Interfaces:** Produces `BriefParseResult(items: list[ParsedBriefItem])`, `BriefParser.parse(chunks: list[SourceChunk]) -> tuple[list[NormalizedBrief], list[BatchParseIssue]]`.

- [ ] **Step 1: Write failing tests** using an injected fake structured provider: valid chunks retain source locators; one invalid response retries twice then yields only an issue for that chunk; total output over 200 raises `ValueError`.
- [ ] **Step 2: Run** focused tests; expect missing parser models.
- [ ] **Step 3: Add strict Pydantic output** where every parsed item contains `source_locator`, `source_excerpt`, product identity fields, `specifications`, and `creative_request`; validators reject source locators not present in the input chunk set.
- [ ] **Step 4: Implement bounded chunk parsing** with a provider protocol `structured(schema_type, instructions, text, image_paths)` and exactly `settings.batch_parse_max_retries + 1` attempts per failed chunk; catch validation/value errors per chunk, not for the file.
- [ ] **Step 5: Run** focused and existing provider tests plus Ruff; expect pass.
- [ ] **Step 6: Commit** with `feat: structure free-form video briefs`.

### Task 4: Build a Rebuildable Qdrant Product Index

**Files:** Create `src/video_director/product_index.py`, `tests/unit/test_product_index.py`; modify `pyproject.toml`, `src/video_director/config.py`, `.env.example`, `src/video_director/providers/openai_provider.py`, `src/video_director/repos.py`.

**Interfaces:** Produces `EmbeddingProvider.embed(texts: list[str]) -> list[list[float]]`, `ProductVectorIndex.upsert(product_id: str) -> None`, `search(text: str, limit: int=5) -> list[VectorHit]`, `rebuild() -> int`.

- [ ] **Step 1: Write failing tests** with in-memory fake vector transport proving only confirmed SKU products are indexed, payloads contain SQL product IDs/attributes, aliases and family facts enter retrieval text, and rebuild deletes stale points.
- [ ] **Step 2: Run** focused tests; expect missing index module.
- [ ] **Step 3: Add** `qdrant-client>=1.15,<2` and settings for URL, API key, collection, embedding model, vector size, and timeout; API keys remain `SecretStr` and absent from `public_summary()`.
- [ ] **Step 4: Extend OpenAI provider** with `embed(texts)` using configured model and verify returned vector count/dimensions; map transient SDK errors to `TransientProviderError`.
- [ ] **Step 5: Implement index adapter** with collection cosine distance, UUID product IDs as point IDs, SQL hydration on every search result, and no product facts accepted back from Qdrant.
- [ ] **Step 6: Run** focused, config-secret, and catalog tests plus Ruff; expect pass without a live Qdrant server.
- [ ] **Step 7: Commit** with `feat: index confirmed SKU products`.

### Task 5: Match with Exact SQL, Hard Rules, and Evidence Review

**Files:** Create `src/video_director/product_matcher.py`, `tests/unit/test_product_matcher.py`; modify `src/video_director/models.py`, `src/video_director/config.py`, `src/video_director/repos.py`.

**Interfaces:** Produces `ProductMatcher.match(brief: NormalizedBrief) -> MatchDecision` and `EvidenceReviewer.review(brief, candidates) -> EvidenceReview`.

- [ ] **Step 1: Write failing tests** proving exact SKU and alias matches return `1.0` without vector/LLM calls; explicit color/model/spec conflicts block auto match; only five hydrated candidates reach the reviewer; `0.90`/`0.65` boundaries classify exactly.
- [ ] **Step 2: Run** focused tests; expect missing matcher.
- [ ] **Step 3: Add repository candidate hydration** returning SKU, aliases, family brand/name, model, color, specifications, confirmed analysis, and image availability strictly from SQL.
- [ ] **Step 4: Implement normalized hard comparisons** using NFKC/case folding; non-empty unequal model or color is a conflict, brand conflict is a conflict, and any same-named specification with unequal normalized values is a conflict.
- [ ] **Step 5: Implement semantic scoring** as `vector*0.45 + attribute*0.35 + evidence*0.20`; any conflict caps classification at `review_required`; zero remaining candidates returns `unmatched`.
- [ ] **Step 6: Implement strict evidence output** `candidate_product_id`, `score` in `[0,1]`, `evidence`, `reason`; reject IDs outside supplied candidates and never accept an LLM-suggested SKU.
- [ ] **Step 7: Run** matcher/catalog tests and Ruff; expect pass.
- [ ] **Step 8: Commit** with `feat: match briefs to reviewed SKU candidates`.

### Task 6: Orchestrate Batch Parsing and Matching

**Files:** Create `src/video_director/batch_service.py`, `tests/integration/test_batch_service.py`; modify `src/video_director/web.py` service graph.

**Interfaces:** Produces `BatchService.import_and_match(filename: str, payload: bytes) -> str`, `rematch_item(item_id: str) -> MatchDecision`.

- [ ] **Step 1: Write failing integration tests** for SQL exact-match bypass, per-item parse/match isolation, Qdrant outage leaving semantic items `review_required` without blind matching, count aggregation, and no `runs` rows created.
- [ ] **Step 2: Run** focused tests; expect missing service.
- [ ] **Step 3: Implement hash/idempotency** using SHA-256 source hash and item content hash; standard files use deterministic parsing, free-form files use `BriefParser`, then each valid item is persisted before matching.
- [ ] **Step 4: Catch semantic dependencies per item** (`TransientProviderError`, Qdrant transport errors, validation errors), save an auditable reason, continue other items, and recompute batch counters transactionally.
- [ ] **Step 5: Wire injected matcher/parser/index into `Services`** while tests use fakes and application startup performs no network call.
- [ ] **Step 6: Run** batch service, catalog import, web, and workflow tests plus Ruff; expect pass.
- [ ] **Step 7: Commit** with `feat: import and match video batches`.

### Task 7: Add Manual Matching Review UI and Freeze Contracts

**Files:** Create `src/video_director/templates/batch_new.html`, `src/video_director/templates/batch_review.html`, `tests/integration/test_batch_review_web.py`; modify `src/video_director/web.py`, `src/video_director/templates/base.html`, `src/video_director/static/app.css`, `README.md`.

**Interfaces:** Produces `GET/POST /batches/new`, `GET /batches/{batch_id}/review`, `POST /batch-items/{item_id}/review`, and `POST /batch-items/{item_id}/rematch`.

- [ ] **Step 1: Write failing route tests** for upload accepts `.docx,.xlsx,.csv`, status filters, source excerpt and top-five candidate display, manual SKU selection requiring reviewer/reason, and absence of any start-video action.
- [ ] **Step 2: Run** focused tests; expect 404.
- [ ] **Step 3: Add routes** with 20 MB request bound delegated to the parser, 303 redirect after import/review, 404 for foreign item/batch IDs, and 422 for missing reviewer/reason or invalid candidate product.
- [ ] **Step 4: Build review UI** with counters, filters for auto/review/unmatched/invalid, source evidence, current score/reason, SQL-backed product image/SKU/attributes, conflict badges, and explicit manual selection.
- [ ] **Step 5: Document operator workflow** and Qdrant rebuild/recovery; state that this phase never creates paid tasks.
- [ ] **Step 6: Run full verification**: `ruff check src tests`, `pytest -q`, `video-director doctor`, `git diff --check`, and `git status --short`; expect all pass and only intended source/docs/tests visible.
- [ ] **Step 7: Commit** with `feat: add batch matching review UI`.

## Phase Boundary

This phase ends when users can upload standard or free-form briefs, inspect auditable product matches, and manually select a concrete confirmed SKU. It does not create `run` records, spend budget, or schedule video generation. Those behaviors belong exclusively to `2026-07-19-batch-video-orchestration.md`.
