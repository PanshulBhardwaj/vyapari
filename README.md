# VyaparAI

AI-assisted financial operations for Indian MSMEs and CA firms. You upload purchase invoices. VyaparAI extracts them with OCR and an LLM, then checks the GST with deterministic rules. It flags duplicates and unusual bills, reconciles against GSTR-2B, and answers questions about your own numbers in English, Hinglish or Hindi. A person reviews every invoice before it counts.

```
backend/    FastAPI · SQLAlchemy · Alembic · PostgreSQL · Celery/Redis · scikit-learn   (58 tests)
frontend/   React 19 · TypeScript · Tailwind v4 · Motion · Recharts · Lucide
demo_data/  SYNTHETIC demo invoices + GSTR-2B file (all companies/GSTINs invented)
docs/       ARCHITECTURE.md · SECURITY_TESTS.md · EVALUATION_RESULTS.md · openapi.json
```

## Quick start (Windows, VS Code)

Prerequisites: Python 3.12+, Node 20+, PostgreSQL 16 (Redis is optional for local dev).

```powershell
# 1. Database (psql as the postgres superuser)
psql -U postgres -c "CREATE USER vyapar WITH PASSWORD 'vyapar' CREATEDB;"
psql -U postgres -c "CREATE DATABASE vyaparai OWNER vyapar;"
psql -U postgres -c "CREATE DATABASE vyaparai_test OWNER vyapar;"

# 2. Backend
cd backend
python -m venv .venv; .\.venv\Scripts\Activate.ps1
pip install -r requirements-dev.txt
copy .env.example .env            # add GEMINI_API_KEY (or another provider) if you have one
alembic upgrade head
python -m scripts.demo_invoices --out ..\demo_data
python -m scripts.seed_demo        # optional: labelled demo org with 8 months of synthetic history
uvicorn app.main:app --reload --port 8000

# 3. Frontend (new terminal)
cd frontend
npm install
npm run dev                         # http://localhost:5173  (proxies /api to :8000)
```

On macOS/Linux, use `source .venv/bin/activate` and `cp` instead.

**Demo logins** (created by `seed_demo`, synthetic data only):
- `owner@demo.vyaparai.dev` / `DemoOwner#2026` (business owner)
- `ca@demo.vyaparai.dev` / `DemoCA#2026x` (CA firm, authorised for the business)

**Full stack in Docker:** `copy backend\.env.example backend\.env` then `docker compose up --build`. Open http://localhost:8080 for nginx, API, a Celery worker, Postgres and Redis. To seed: `docker compose exec api python -m scripts.seed_demo`.

## LLM providers
Set `LLM_PROVIDER` to `gemini` (default), `openai`, `anthropic`, `ollama` or `rules`, and add the matching key. If no key is set, the app uses its built-in rule-based extractor and intent router. Everything still works; it is just less flexible on unusual layouts. Keys live only in `backend/.env` and are never sent to the browser.

**Scanned PDFs and photos** need PaddleOCR: `pip install -r requirements-ocr.txt`. Digital PDFs are read from their text layer and do not need it.

## Demo script (spec §16)
1. Sign in as the demo owner. The dashboard shows 8 months of labelled synthetic history.
2. **Upload:** drag in all five files from `demo_data/`. Each one shows live stages: OCR, then extraction, then GST checks.
3. **01 normal:** fields come back with high confidence and validate cleanly. Click **Confirm**.
4. **02 GST discrepancy:** CGST ≠ SGST and the tax doesn't match the rate, so GST-007/008/010 fail. Confirming asks for an override reason.
5. **03 duplicate (renamed file):** it is flagged with the reasons "same checksum" and "same vendor + number". Mark it as a duplicate, then reject it.
6. **04 high value:** confirm it. The alerts read "5.0× this vendor's typical invoice" and "spend jump". They are labelled as a prompt to check, not as fraud.
7. **05 difficult layout:** the invoice number, date, items and amounts come back marked missing. Correct them in the review screen and add IGST (inter-state). It then validates, and the correction history keeps the original extraction.
8. The dashboard, vendors and forecast update. **GST → Import GSTR-2B**: upload `demo_data/gstr2b_synthetic.csv` to see matched, mismatch and missing-in-books rows.
9. **AI Assistant**: try "Is mahine kitna GST pay kiya?" and "Which invoices need attention?".
10. **Invoices → Excel export**. The **Audit history** page shows every step.

## Tests and evaluation
```powershell
cd backend
pytest -q                                 # 58 tests: GST engine, end-to-end flow, 15-item security suite, ML, reconciliation
python -m scripts.evaluate --n 120        # writes docs/EVALUATION_RESULTS.md (synthetic, labelled)
python -m scripts.evaluate_real --dir ..\real_invoices --truth ..\real_invoices\ground_truth.csv   # your hand-labelled real invoices -> docs/EVALUATION_REAL.md
cd ..\frontend; npm run build             # type-check + production build
```
Tests use the `vyaparai_test` database. It is wiped and re-migrated on every run. Set `TEST_DATABASE_URL` to change it.

Label real invoices with `real_invoices_template.csv` (one row per file; leave a cell empty if the value isn't printed). The `real_invoices/` folder is git-ignored because it holds business data.

## Configuration
Every variable is documented in `backend/.env.example`. For production, set `APP_ENV=production`, a random `JWT_SECRET`, `COOKIE_SECURE=true`, `REQUIRE_EMAIL_VERIFICATION=true`, an email provider, S3 storage, `USE_CELERY=true`, and ClamAV. Then read the open issues in `docs/SECURITY_TESTS.md`.

## API
Interactive docs are at http://localhost:8000/api/docs, and the static spec is `docs/openapi.json`. Every tenant endpoint takes `Authorization: Bearer <token>` and `X-Org-Id: <organisation id>`. Lists are paginated. Errors look like `{"detail": ..., "errors": [{field, message}]}`.

## Account and data features
- **Two-factor sign-in:** Profile & security → Set up two-factor sign-in. Works with Google Authenticator, Microsoft Authenticator or Authy; 10 single-use recovery codes.
- **Email:** set `EMAIL_BACKEND=smtp` and the `SMTP_*` values in `backend/.env` (Gmail needs an app password). With `console`, links are printed in the backend terminal.
- **Data and privacy:** Settings → export everything as a zip, set how long uploaded files are kept, or delete the organisation. Run `python -m scripts.retention` daily (Windows Task Scheduler) to apply the retention setting.
- **Tally:** Invoices → Tally XML exports confirmed invoices as purchase vouchers. In Tally Prime: Gateway of Tally → Import → Transactions. Set your ledger names under Settings → Tally export.
- **Voice:** the mic button on the AI Assistant page (Chrome or Edge) and "Read answers aloud". English (India) or Hindi follows the language selector.

## What is not built yet
WhatsApp intake, Zoho Books, subscription billing (only the signed-webhook boundary exists) and live GST portal access (needs an authorised GST Suvidha Provider). See `docs/ARCHITECTURE.md` → *Status against the spec*.
