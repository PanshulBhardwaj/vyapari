# VyaparAI — architecture, decisions and project-report material

## Research question
*How effectively can a hybrid OCR, LLM and rule-based validation framework automate invoice information extraction and GST discrepancy detection for heterogeneous Indian business invoices?*

## System overview (modular monolith)

```
React + TS (Vite, Tailwind, Motion, Recharts)
        │  same-origin /api (access token in memory, refresh token httpOnly cookie)
FastAPI ── deps.py: authenticate → resolve organisation (membership or CA grant) → permission check
   ├── routers/        auth · organizations · invoices · gst · vendors · analytics · assistant · audit · billing
   ├── services/       files (signatures, scan) · storage (local/S3) · ocr · llm (providers) · extraction
   │                   gst (deterministic rules) · duplicates · invoices · reconciliation · analytics · assistant
   ├── ml/             anomaly (rules + robust z + Isolation Forest) · forecast (MA vs regression) · health
   └── jobs.py         Celery+Redis worker, or in-process thread in dev
PostgreSQL (Alembic migrations, append-only audit trigger) · Redis · private object storage
```

## Invoice pipeline
1. Upload → extension + magic-byte + declared-MIME check, PDF active-content block, image decompression guard, optional ClamAV, 10 MB cap.
2. SHA-256 checksum, private storage key `org/invoice/random`, `ProcessingJob` row, background job; the HTTP request returns 202 immediately.
3. OCR: digital PDFs use the embedded text layer (exact); scans/photos use PaddleOCR (optional install) with words regrouped into reading-order lines.
4. Extraction: configured LLM returns JSON for a fixed schema (document text wrapped as untrusted data; no tools) → Pydantic validation. If no provider/key or the output is invalid, a rule-based Indian-invoice parser is used. The provider actually used is stored on the job.
5. Confidence per field = model/parser confidence × OCR quality, + literal presence in the document, capped when deterministic checks fail (bad GSTIN check digit, arithmetic mismatch, implausible date). Categories: high ≥ 0.85, medium ≥ 0.60, low.
6. Deterministic GST validation (versioned rule set `RULESET_VERSION`) and server-side recomputation from line items.
7. Duplicate detection (checksum, GSTIN + normalised number, GSTIN + date + amount, fuzzy near-match). Flags only.
8. Status `needs_review` — **nothing is auto-confirmed**. Confirmation requires all required fields, and any failed rule or open duplicate needs a written override reason (audited).
9. On confirm: vendor upsert by GSTIN, payable created, anomaly rules run; dashboards read only confirmed invoices.

## GST rules (v2026.12.1)
| Rule | Check |
|---|---|
| GST-001/002 | GSTIN format (2-digit state + PAN + entity + Z + check) and base-36 check digit. Explicitly *not* proof of active registration. |
| GST-003 | Required fields; 16-char invoice number limit; future dates |
| GST-004 | qty × rate − discount = line taxable (±₹1) |
| GST-005 | Rate is a valid slab (0, 0.1, 0.25, 1, 1.5, 3, 5, 6, 7.5, 12, 18, 28, 40) |
| GST-006 | Σ line taxable = stated taxable |
| GST-007 | Intra-state ⇒ CGST = SGST, no IGST; inter-state ⇒ IGST only (supplier state vs place of supply / buyer state) |
| GST-008 | Tax charged = Σ taxable × rate |
| GST-009/010 | Total = taxable + tax + cess + other charges + round-off; and vs total recomputed from lines |

## AI assistant (grounded by construction)
Question → intent (regex router for English/Hinglish/Devanagari; LLM fallback restricted to an enum of 8 tools and 6 periods) → read-only analytics function called with the **server-side** `org_id` → answer rendered from a template with the returned numbers in the detected language. The LLM never writes SQL, never sees data, and never produces a number. Every query is logged in `assistant_logs`.

## ML components
* **Anomaly detection**: rules on confirm (robust z-score vs vendor median/MAD, new-vendor p95 test, overridden tax inconsistencies, repeated numbers, vendor name changes for one GSTIN, purchase-frequency and spend jumps) + on-demand **Isolation Forest** (5 features, contamination 0.05, ≥ 30 invoices) with per-feature z-score explanations. Wording never says "fraud".
* **Forecasting**: monthly confirmed outflow; 3-month moving average (baseline) vs linear regression, compared by rolling-origin backtest (MAE/RMSE); the lower-error method is used; ~80% bands from backtest residuals widening with √h; refuses below 6 months.
* **Health score**: payment discipline, expense stability (1 − CV), GST reconciliation match rate, invoice management; equal weights over components that have data, with reasons and suggestions. Labelled as not a credit score.

## Multi-tenancy & roles
Every tenant table carries `organization_id`; every query filters by the context resolved in `deps.get_org_context`. Foreign ids return 404 (no enumeration). Roles: org_owner, org_admin, employee, client_reviewer, ca_admin, ca_staff (+ platform admin flag that cannot be set through the API). A CA member's permissions inside a client = client-granted scope (read/review/full) ∩ the member's CA role.

## Engineering decisions (documented per spec §18)
| Decision | Why |
|---|---|
| `/api/...` paths with OpenAPI version 1.0.0 rather than `/api/v1` | Matches the spec's endpoint list; a `/v2` prefix can be added beside it when a breaking change appears. |
| Stated vs computed amounts stored separately | Keeps what the vendor actually billed (needed for disputes/ITC) while never trusting it for checks. |
| Rule-based extractor ships alongside LLMs | App works fully offline and in tests; also the baseline for evaluating the LLM path. |
| Assistant answers are templated | Guarantees the "LLM must not invent numbers" requirement instead of hoping for it. |
| Thread pool when `USE_CELERY=false` | Zero-infra local dev; production compose runs a Celery worker. |
| Category from HSN/SAC chapter | Deterministic and explainable; user can override per invoice. |
| Income not modelled yet | MVP tracks purchases/payables; dashboard says so instead of showing an invented figure. |

## Status against the spec
**Implemented and tested**: all P0 items; P1 anomaly detection, vendor intelligence, forecasting, grounded assistant, health score, Hindi/Hinglish text; GSTR-2B import + reconciliation with human review; CA workspaces; audit; 15-item security suite; evaluation harness; Docker.

**Added after the MVP**: two-factor sign-in (TOTP), SMTP email, data export/deletion/retention, voice input/output (browser speech APIs), Tally Prime XML export.

**Not yet implemented**: WhatsApp intake; Zoho Books; live GST portal access (needs a GSP); subscription billing (only the signed-webhook boundary exists); CI pipeline.

## Report outline mapping
Problem statement & objectives → README + this file · Literature/technology review → write-up (PaddleOCR, LLM structured outputs, Isolation Forest, rolling-origin evaluation) · Architecture & methodology → this file · Dataset → `backend/scripts/demo_invoices.py` (synthetic, labelled) · Implementation → code · Evaluation & results → `docs/EVALUATION_RESULTS.md`, `docs/SECURITY_TESTS.md` · Limitations & future scope → "Not yet implemented" above and the "Not yet measured" section of the evaluation.
