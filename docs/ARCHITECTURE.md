# SpendGuard AI — System Architecture & Engineering Specification

**Version:** 1.0.0  
**Status:** Phase 1 Approved  
**Date:** 2026-12-27

---

## 1. Market Research & Differentiation

### Existing Solutions & Limitations
| Category | Examples | Key Limitations |
|---|---|---|
| Expense / Reimbursement | Expensify, Shoeboxed, Zoho Expense | Built for corporate reporting & mileage, not personal ownership; weak warranty/return tracking; no product-level repair ledger; subscription creep. |
| Cloud Drive / Notes | Google Drive, Apple Notes | Unstructured file dumps; no tax/GST breakdown; no expiry alerts; poor search over line items & serial numbers. |
| CA / GST OCR Tools | DigiParser, AccuRaik, CA Saarthi AI | Built for B2B TallyPrime/GSTR-1 filing, not consumer lifecycle intelligence, offline mobile capture, or natural-language personal queries. |
| E-commerce Order Histories | Amazon, Flipkart, Apple | Siloed by merchant; offline retail purchases, cash/card slips, and third-party repair bills are missing. |

### SpendGuard AI Differentiators
1. **Product Lifecycle Ownership Graph** — Links original purchase invoices, extended warranties, service visits, repair bills, and maintenance spend into one permanent product timeline with one-click **Warranty Claim Packet** export.
2. **Zero-Fabrication Provenance Tracking** — Every extracted field stores `{value, confidence, source, evidence_snippet, needs_review}`. Missing warranty/return/serial fields remain `null` and are never hallucinated. Originals are immutable and SHA-256 checksummed.
3. **India-First GST + Global Retail Intelligence** — Extracts and checksum-validates 15-character GSTINs, HSN/SAC codes, intra-state CGST/SGST splits vs. inter-state IGST, cess, VAT, and sales tax.
4. **Tiered, Cost-Optimized AI Pipeline** — Digital PDF fast-path bypasses OCR; Tier 0 deterministic parser handles structured extraction at 0 LLM tokens; Tier 1 handles local validation & dedup; Tier 2 optional cloud LLM escalation runs only on low-confidence documents with prompt minimization and SHA-256 response caching.
5. **SQL-First Personal Purchase Intelligence** — Natural-language questions route through a deterministic intent planner to indexed PostgreSQL full-text (`tsvector`) + trigram (`pg_trgm`) + aggregate queries with exact invoice citations and sub-20ms latency.
6. **True Offline-First Mobile & Web Sync** — Local SQLite/IndexedDB source of truth, persistent upload queue, optimistic concurrency (`sync_version`), and explicit conflict resolution (never silently overwriting user edits).

---

## 2. High-Level System Architecture

```mermaid
flowchart TB
    subgraph Clients["Cross-Platform Clients"]
        Web["Web App (React 19 + TS + Vite)\nIndexedDB Offline Store + Sync Queue"]
        Mobile["Mobile App (Flutter 3.50 — Android & iOS)\nSQLite Offline Store + Camera Scanner"]
    end

    subgraph API["FastAPI Modular Monolith (Python 3.12)"]
        MW["Security & Observability Middleware\nCORS, CSP/HSTS, Rate Limiter, Request ID"]
        Auth["Auth & Tenant Isolation\nArgon2id + JWT + Rotating Refresh"]
        Receipts["Receipts & Storage API\nMagic-Byte Check, SHA-256, Immutable Blobs"]
        Products["Product Lifecycle API\nOwnership, Warranties, Repairs, Claim Packet"]
        Intel["Purchase Intelligence API\nIntent Router + Hybrid Search + Analytics"]
        Sync["Offline Sync API\nDelta Pull, Optimistic Push, Conflict Ledger"]
        Worker["Async Job Runner\nFOR UPDATE SKIP LOCKED + Backoff"]
    end

    subgraph AI["Tiered AI & Document Intelligence Engine"]
        Pre["Image Preprocessor\nEXIF, Resize, Deskew, Blur Score"]
        OCR["Hybrid OCR Layer\nDigital PDF Fast-Path / Tesseract 5"]
        T0["Tier 0 Parser (0 tokens)\nGSTIN Mod-36, Tax Math, Warranty Rules"]
        T1["Tier 1 Local Validator\nDedup Signals, Confidence Calibration"]
        T2["Tier 2 Optional LLM Adapter\nPrompt Minimization, Cache, Fallback"]
    end

    subgraph Data["Data & Infrastructure"]
        PG["PostgreSQL 16\nACID, tsvector, pg_trgm, Jobs Queue"]
        Store["Object Storage\nContent-Addressed Local / S3-Compatible"]
        Redis["Redis 7 (Optional)\nDistributed Cache & Rate Limits"]
    end

    Web --> MW
    Mobile --> MW
    MW --> Auth & Receipts & Products & Intel & Sync
    Receipts --> Store
    Receipts --> PG
    Products --> PG
    Intel --> PG
    Sync --> PG
    Worker --> PG
    Worker --> Store
    Worker --> Pre --> OCR --> T0 --> T1
    T1 -. low confidence .-> T2
    MW -. optional .-> Redis
```

---

## 3. Core Data Model (PostgreSQL 16)

```mermaid
erDiagram
    USERS ||--o{ REFRESH_TOKENS : has
    USERS ||--o{ RECEIPTS : owns
    USERS ||--o{ PRODUCTS : owns
    USERS ||--o{ NOTIFICATIONS : receives
    USERS ||--o{ AUDIT_LOGS : generates
    USERS ||--o{ JOBS : queues
    RECEIPTS ||--o{ RECEIPT_ITEMS : contains
    RECEIPTS ||--o{ RECEIPT_FIELDS : provenance
    PRODUCTS ||--o{ PRODUCT_EVENTS : lifecycle
    RECEIPTS ||--o{ PRODUCT_EVENTS : linked_doc
    PRODUCTS ||--o| RECEIPTS : primary_invoice

    USERS {
        uuid id PK
        string email UK
        string password_hash
        string full_name
        string default_currency
        string locale
        jsonb notification_prefs
        boolean is_active
        timestamp created_at
    }
    RECEIPTS {
        uuid id PK
        uuid user_id FK
        uuid product_id FK
        string file_sha256
        string storage_key
        string original_filename
        string mime_type
        bigint file_size
        string status
        string doc_type
        string merchant_name
        string merchant_gstin
        string invoice_number
        date purchase_date
        string currency
        numeric subtotal
        numeric tax_total
        numeric cgst_amount
        numeric sgst_amount
        numeric igst_amount
        numeric cess_amount
        numeric discount_amount
        numeric total_amount
        string category
        string payment_method
        date warranty_expiry
        date return_deadline
        text warranty_terms
        text return_terms
        string serial_number
        float overall_confidence
        boolean needs_review
        boolean is_verified
        boolean is_duplicate
        uuid duplicate_of_id
        text raw_text
        tsvector search_vector
        int sync_version
        timestamp updated_at
        timestamp deleted_at
    }
    PRODUCTS {
        uuid id PK
        uuid user_id FK
        uuid purchase_receipt_id FK
        string name
        string brand
        string model_number
        string serial_number
        string category
        date purchase_date
        numeric purchase_price
        string currency
        date warranty_expiry
        int warranty_months
        date return_deadline
        string status
        numeric total_repair_cost
        int sync_version
        timestamp updated_at
        timestamp deleted_at
    }
    PRODUCT_EVENTS {
        uuid id PK
        uuid user_id FK
        uuid product_id FK
        uuid receipt_id FK
        string event_type
        date event_date
        string title
        text notes
        numeric cost
        string currency
        string provider_name
        timestamp created_at
    }
```

---

## 4. Processing Pipeline & AI Optimization Design

```mermaid
flowchart LR
    U["Upload\n(JPG/PNG/PDF/EML/TXT)"] --> V["Validate\nMagic bytes + Size + SHA-256"]
    V --> D{"Exact SHA-256\nDuplicate?"}
    D -- Yes --> F["Flag Duplicate\nLink Original"]
    D -- No --> Q["Enqueue Job\n(Idempotency Key)"]
    Q --> R{"File Type"}
    R -- "Digital PDF / EML / TXT" --> TP["Direct Text Parse\n(Zero OCR Cost)"]
    R -- "Image / Scanned PDF" --> IP["Preprocess\nEXIF + Max 2200px\nDeskew + Contrast\nBlur Check"]
    IP --> OC["Tesseract OCR\nPer-word confidence"]
    TP --> T0["Tier 0 Extraction\nRegex + GSTIN Mod-36\nMath Reconciliation"]
    OC --> T0
    T0 --> T1["Tier 1 Validation\nFuzzy Dedup + Rules\nCategory Classifier"]
    T1 --> C{"Confidence < 0.72\n& LLM Enabled?"}
    C -- Yes --> T2["Tier 2 LLM\nMinified PII-Redacted\nSHA-256 Cache + Retry"]
    C -- No --> S["Persist Fields\n+ Provenance + Alerts"]
    T2 --> S
```

### Measurable Targets (Phase 4 Benchmarks)
| Metric | Baseline Target | Optimized Target |
|---|---|---|
| Digital PDF Extraction Latency (p50) | ~1,800 ms (rasterize+OCR) | < 60 ms (text fast-path) |
| Scanned Image OCR Latency (p50) | ~2,500 ms (full-res raw) | < 1,200 ms (smart resize + preprocess) |
| Field Extraction Accuracy (clean digital) | ≥ 85% | ≥ 96% exact/normalized |
| GSTIN Checksum Validation | None | 100% deterministic mod-36 check |
| LLM Tokens per Receipt (average) | ~1,800 tokens (naive) | 0 tokens (Tier 0) / ≤ 450 tokens (escalated) |
| Repeat Document LLM Cost | Full re-call | 0 tokens (SHA-256 extraction cache) |
| NL Intelligence Query Latency (p95) | ~1,200 ms (LLM RAG) | < 25 ms (SQL intent planner) |

---

## 5. Offline-First & Synchronization Protocol

1. **Client Source of Truth**: Web uses IndexedDB (`spendguard_offline`); Mobile uses SQLite (`spendguard.db`).
2. **Idempotent Client IDs**: Newly created records carry client-generated UUIDs (`client_id`) and idempotency keys for queued file uploads.
3. **Sync Cursor**: Clients send `GET /api/v1/sync/pull?since=<ISO_timestamp>&limit=200` to fetch deltas (including tombstones via `deleted_at`).
4. **Optimistic Concurrency**: Every mutable record carries `sync_version` (integer, incremented on every server mutation). When pushing mutations via `POST /api/v1/sync/push`, the server compares `base_version` with current `sync_version`.
5. **Conflict Handling**: If `base_version != current.sync_version`, the server **never overwrites silently** — it records a `conflict` entry containing both `server_snapshot` and `client_payload` for explicit user resolution (`keep_server`, `keep_client`, or field-by-field `merge`).

---

## 6. Security & Privacy Architecture

- **Authentication**: Argon2id password hashing; 15-minute HS256 JWT access token with `jti`; 30-day opaque refresh token stored as SHA-256 hash with family-based reuse detection (compromise revokes entire family).
- **Authorization**: Strict multi-tenant isolation — every query filters by `user_id = current_user.id`. IDOR attempts return `404` (no resource existence oracle).
- **File Security**: Magic-byte validation (`%PDF`, JPEG/PNG/WEBP/TIFF headers, MIME whitelist), 20 MB cap, randomized UUID storage keys (zero path traversal), `Content-Disposition: attachment` + `X-Content-Type-Options: nosniff` on downloads.
- **PII & LLM Privacy**: Optional cloud LLM calls redact emails, phone numbers, card last-4/PAN/bank numbers before sending OCR text.
- **Audit Logging**: Immutable append-only `audit_logs` table tracking login, register, token reuse, upload, edit, verify, export, delete, and sync conflicts.
- **Data Portability & Erasure**: `GET /api/v1/account/export` streams full JSON export; `DELETE /api/v1/account` performs cascading DB + physical blob erasure.

---

## 7. Failure Modes & Mitigations

| Failure Scenario | Mitigation |
|---|---|
| Unreadable / blurry photo | Blur variance check flags image quality warning, stores original, marks `needs_review = true`. |
| Duplicate upload (same image or re-scanned invoice) | Dual check: exact SHA-256 file hash + fuzzy composite `(merchant, invoice_no, date, total)`. Never silently discards; links & warns user. |
| Worker crash mid-job | PostgreSQL job lease timeout + `FOR UPDATE SKIP LOCKED` reclaims stale `running` jobs automatically. |
| Cloud LLM timeout / rate limit / outage | Circuit breaker + exponential backoff with jitter + automatic graceful fallback to Tier 0 output. |
| Concurrent offline edits across Web & Mobile | `sync_version` optimistic locking returns conflict record; UI renders side-by-side resolution modal. |
| Malformed/corrupt PDF or bomb image | `PIL.Image.MAX_IMAGE_PIXELS` cap, strict parser exception containment, PDF page cap (max 25 pages). |

---

## 8. Key Architectural Decision Records (ADRs)

- **ADR-001 — Modular Monolith over Microservices**: Single FastAPI codebase with clean domain modules (`auth`, `receipts`, `products`, `intelligence`, `sync`, `notifications`, `ai`, `jobs`). Simpler transactions, lower latency, zero network serialization overhead, easy container scaling.
- **ADR-002 — PostgreSQL-Backed Job Queue (`FOR UPDATE SKIP LOCKED`)**: Eliminates dual-write anomalies between DB transactions and external message brokers. Supports idempotency keys, retries, exponential backoff, and dead-letter states natively. Optional Redis stays focused on caching/rate limiting.
- **ADR-003 — Hybrid Tiered AI Pipeline (Tesseract + Rules + Optional LLM)**: Works 100% locally with zero API fees and zero data exfiltration by default, while supporting drop-in Gemini/OpenAI-compatible escalation for messy handwritten/low-confidence receipts.
- **ADR-004 — SQL-First Natural Language Intelligence**: Intent parser translates user questions into parameterized SQL queries over `tsvector` + `pg_trgm` indexes—accurate, auditable, fast (<25ms), zero hallucinated numbers.
- **ADR-005 — Flutter for Cross-Platform Mobile**: Preinstalled Flutter 3.50.0 / Dart 3.14.0 builds native Android & iOS from a single codebase with full camera, file, notification, and offline SQLite support.
