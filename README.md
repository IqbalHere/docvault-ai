# DocVault AI — Multi-Tenant Permission-Aware Enterprise RAG

[![Python 3.11](https://img.shields.io/badge/Python-3.11-blue.svg)](https://www.python.org/)
[![Django 5.2](https://img.shields.io/badge/Django-5.2-092E20.svg)](https://www.djangoproject.com/)
[![PostgreSQL + pgvector](https://img.shields.io/badge/PostgreSQL-pgvector%20HNSW%20%2B%20GIN-336791.svg)](https://github.com/pgvector/pgvector)
[![Celery + Redis](https://img.shields.io/badge/Async-Celery%20%2B%20Redis-DC382D.svg)](https://docs.celeryq.dev/)

**Repository:** [github.com/IqbalHere/docvault-ai](https://github.com/IqbalHere/docvault-ai)  
**Live Demo Deployment:** _Add deployed Render / Railway URL upon release_  
**60-Second Walkthrough:** _Add Loom walkthrough recording URL upon release_

DocVault AI is a multi-tenant, permission-aware Retrieval-Augmented Generation (RAG) knowledge base built with **Django 5.2**, **Django REST Framework**, **PostgreSQL (`pgvector` + Full-Text Search)**, **Celery**, **Redis**, **HTMX**, and **Uvicorn ASGI**. Every search query enforces Organization and Department Role-Based Access Control (RBAC) directly inside the PostgreSQL SQL layer before dense vector similarity and lexical keyword rankings are fused and streamed to the LLM context window.

---

## System Architecture

```mermaid
flowchart LR
    subgraph Ingestion ["Asynchronous Document Ingestion Path"]
        U1["User Upload (.pdf / .md, <= 20MB)"] --> V1["Django View / DRF API<br/>MIME & Magic-Byte Check + UUID Path"]
        V1 --> DB1[("PostgreSQL<br/>Document: pending")]
        V1 --> R1[("Redis Broker")]
        R1 --> C1["Celery Worker<br/>PyMuPDF/PyPDF Extract -> 500-Token Chunker<br/>-> Batch 1536-d Embeddings -> SearchVector"]
        C1 --> DB2[("PostgreSQL + pgvector<br/>DocumentChunk (HNSW + GIN)<br/>Document: ready")]
        UI1["HTMX Status Polling<br/>(Pending -> Indexing -> Ready)"] -.-> DB2
    end

    subgraph Query ["Zero-Trust Hybrid RAG Query Path"]
        U2["User Prompt + Session/Token"] --> RL["Redis Sliding-Window<br/>Rate Limiter (20 req/hr demo)"]
        RL --> SQL["Mandatory SQL Pre-Filter<br/>org + status=ready + user.departments"]
        SQL --> DENSE["Dense Top-20<br/>pgvector HnswIndex CosineDistance"]
        SQL --> SPARSE["Sparse Top-20<br/>PostgreSQL GinIndex SearchRank"]
        DENSE --> RRF["Reciprocal Rank Fusion (k=60)<br/>Top-5 Chunks"]
        SPARSE --> RRF
        RRF --> SSE["Django Async View (/chat/stream/)<br/>&lt;context&gt; Prompt-Injection Guard -> SSE Tokens"]
        SSE --> DRAWER["Clickable [Doc Title, p. X] Citations<br/>+ Slide-Out Modal Drawer"]
        SSE --> LOG[("QueryLog Telemetry<br/>TTFT, Latency, Tokens, +1/-1 Feedback")]
    end
```

---

## Key Features & Implementation

- **Zero-Trust Multi-Tenant SQL RBAC (`apps/accounts`, `apps/rag`)**:
  - `DocumentChunk` records are strictly pre-filtered by `document__organization=user.organization`, `document__status="ready"`, and `document__allowed_departments__in=user.departments.all()` (`.distinct()`) before HNSW or GIN ranking runs.
  - Role matrix supports **Organization Admin** (upload across all org departments), **Department Lead** (upload within assigned departments), **Standard Employee** (read-only), and **Demo Guest** (read-only demo mode).
- **1-Click Demo Comparison Mode (`/`)**:
  - Pre-seeded **Try as Finance Admin** and **Try as Engineering Intern** buttons (`POST /demo/login/<persona>/`) let evaluators verify department boundaries immediately without creating accounts.
  - Protected by a Redis sliding-window rate limiter (`20` queries/hour per IP/session on demo accounts).
- **Asynchronous Ingestion & HTMX Live Status (`apps/documents`)**:
  - Validates `.pdf` and `.md` payloads (<= 20 MB, MIME + magic-byte checks, randomized UUID storage paths to eliminate traversal vectors).
  - Celery workers extract per-page text (column-aware PyMuPDF with PyPDF fallback, plus Markdown), split recursively into ~500-token chunks with 50-token overlap, batch-generate 1536-dimensional embeddings, populate PostgreSQL `SearchVector`, and update `Pending -> Indexing -> Ready` (or `Failed` with retry).
- **Hybrid Retrieval & Streaming Citations (`apps/rag`)**:
  - Fuses top-20 dense `pgvector` `HnswIndex` cosine candidates with top-20 sparse `GinIndex` `SearchRank` candidates using `1 / (60 + Rank_vec) + 1 / (60 + Rank_fts)`.
  - Async `StreamingHttpResponse` (`POST /chat/stream/`) emits `citations`, `token`, and `done` Server-Sent Events while wrapping retrieved chunks inside `<context>` boundaries to mitigate prompt injection.
  - Inline `[Doc Title, p. X]` tags open an accessible modal `<dialog>` slide-out drawer backed by RBAC-verified `GET /chat/chunks/<id>/`.
- **Evaluation & Observability Dashboard (`apps/evals`)**:
  - `/evals/` surfaces throughput, average & P95 latency, TTFT, token expenditure, `+1 / -1` feedback ratios, golden evaluation run history, and a filterable `QueryLog` audit table.

---

## Quickstart (Docker Compose)

```bash
git clone https://github.com/IqbalHere/docvault-ai.git
cd docvault-ai
cp .env.example .env
docker compose up --build -d
```

On startup, `entrypoint.sh` automatically waits for PostgreSQL, runs migrations (`CREATE EXTENSION vector`), collects static assets, and executes `python manage.py seed_demo_data` to seed:
- **Meridian Labs** (`General`, `Engineering`, `Finance`, `Executive`) with pre-indexed PDF/Markdown fixtures and demo accounts (`finance_admin`, `eng_intern`, `meridian_admin`, `demo_guest`)
- **Northstar Systems** (`General`, `Engineering`, `Finance`) with isolated tenant fixtures for cross-organization verification

Access the application at `http://localhost:8000/`.

---

## Verification & Benchmark Results

### 1. Golden Evaluation Benchmark (`python manage.py run_evals`)

Executed inside the Docker stack against `pgvector/pgvector:pg16` across 20 curated queries (15 positive retrieval cases covering natural prose & exact alphanumeric policy codes + 5 negative RBAC/cross-tenant isolation checks):

```text
=== DocVault AI Golden Evaluation Report (20 Queries) ===
  Recall@5          : 100.0% (15/15)
  RBAC Enforcement  : 100.0% (5/5)
  Avg Retrieval     : 405.8 ms
===========================================================
```

Run anytime:
```bash
docker compose exec web python manage.py run_evals
```

### 2. Automated Security, Ingestion & Retrieval Tests (`pytest`)

```text
tests/test_ingestion.py::test_corrupt_pdf_ingestion_recovers_gracefully_with_failed_status PASSED
tests/test_ingestion.py::test_upload_form_enforces_mime_size_and_randomized_uuid_filename PASSED
tests/test_ingestion.py::test_celery_task_indexes_document_and_creates_1536d_vectors_and_search_vector PASSED
tests/test_ingestion.py::test_standard_and_multicolumn_pdf_extraction_preserves_reading_order_and_pages PASSED
tests/test_ingestion.py::test_recursive_chunker_respects_token_size_and_boundary_overlap PASSED
tests/test_rbac_security.py::test_engineering_intern_cannot_retrieve_restricted_finance_chunks PASSED
tests/test_rbac_security.py::test_finance_admin_resolves_target_finance_chunks PASSED
tests/test_rbac_security.py::test_cross_tenant_isolation_even_with_identical_department_names PASSED
tests/test_rbac_security.py::test_non_ready_documents_are_excluded_from_retrieval PASSED
tests/test_rbac_security.py::test_http_endpoints_enforce_rbac_and_chunk_drawer_isolation PASSED
tests/test_retrieval.py::test_hybrid_rrf_ranks_exact_alphanumeric_code_above_dense_only_distractors PASSED
tests/test_retrieval.py::test_sse_streaming_endpoint_logs_query_and_allows_feedback PASSED
tests/test_retrieval.py::test_demo_rate_limit_blocks_after_20_queries_per_hour PASSED
tests/test_retrieval.py::test_1_click_demo_login_and_health_endpoint PASSED

14 passed in 9.18s
```

Run anytime:
```bash
docker compose exec web pytest
```

---

## Key Routes & REST API

| Endpoint | Method | Auth | Purpose |
| :--- | :--- | :--- | :--- |
| `/` | `GET` | Public | Landing page & 1-Click Demo login |
| `/demo/login/<persona>/` | `POST` | Public | Instant session auth (`finance-admin`, `engineering-intern`, `demo-guest`) |
| `/documents/` | `GET`, `POST` | Session | RBAC-scoped Document Vault & async upload |
| `/documents/status/` | `GET` | Session | HTMX polling partial for ingestion states |
| `/chat/` | `GET` | Session | Conversational RAG workspace & citation drawer |
| `/chat/stream/` | `POST` | Session | Async SSE streaming RAG endpoint |
| `/chat/chunks/<chunk_id>/` | `GET` | Session | RBAC-verified verbatim chunk metadata |
| `/evals/` | `GET` | Admin / Demo | Latency, tokens, feedback & Recall@5 dashboard |
| `/evals/feedback/<log_id>/` | `POST` | Session | Persist `+1` / `-1` query feedback |
| `/api/v1/query/` | `POST` | Token / Session | DRF RBAC-scoped RAG query endpoint |
| `/api/v1/documents/` | `GET`, `POST` | Token / Session | DRF document listing & async ingestion queue |
| `/api/v1/documents/<id>/` | `GET` | Token / Session | DRF document status & chunk count inspection |
| `/api/health/` | `GET` | Public | PostgreSQL, `pgvector`, and Redis health check |

---

## Environment Configuration

Configure providers in `.env` (see [`.env.example`](.env.example)):

- **Embeddings (`EMBEDDING_PROVIDER`)**: `local` (`all-MiniLM-L6-v2` unit-normalized and zero-padded to 1536 dims to preserve exact cosine similarity), `openai` (`text-embedding-3-small`, 1536 dims), `gemini` (`gemini-embedding-001`, 1536 dims), or `hash`.
- **LLM Generation (`LLM_PROVIDER`)**: `auto` (selects configured `GROQ_API_KEY`, `OPENAI_API_KEY`, or `GEMINI_API_KEY`), `ollama` (`OLLAMA_BASE_URL`), or deterministic extractive grounded `fallback` with inline `[Doc Title, p. X]` citations when no external key is set.
