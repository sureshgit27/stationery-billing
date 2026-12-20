# Stationery Billing & Inventory Management

A full-stack, locally deployed stationery-shop billing and stock-management application. The V1 pilot combines a Python/FastAPI API, raw parameterized MySQL queries, a React/Vite frontend, and a Windows local-release launcher.

## Status

**V1.0.0 — local Windows pilot.** The original installation completed 326 backend offline regression tests, 12 frontend tests, committed transaction testing in isolated MySQL schemas, live release smoke and restart checks, and a native logical backup/restore rehearsal. Live database writes were intentionally isolated during testing. The original database was preserved. The backup rehearsal covered a pilot snapshot without populated sales history. The interrupted post-browser live-report checks were not repeated.

This is not a certified commercial GST solution: the current invoice identifier is a unique checkout reference, not a validated statutory invoice-number sequence. Review applicable invoicing and tax requirements, off-device backups, and production security before real commercial use.

## Features

- Administrator and cashier authentication and server-side authorization.
- Categories, products, SKU/barcode search, bulk selling units, customer management.
- POS cart quotes with discounts, GST, rounding, split payments and credit billing.
- Transactional checkout and stock deduction with duplicate-request protection.
- Inventory purchases, adjustments, stock movements, low-stock and ledger reconciliation.
- Invoice history, partial returns, full cancellation, restock and refund accounting.
- Dashboard, sales, inventory, payment and receivable reporting.
- Compiled React UI hosted by the local FastAPI server for daily use.

## Technology

| Layer | Stack |
| --- | --- |
| Frontend | React, Vite, Tailwind CSS, Lucide, Axios |
| Backend | Python, FastAPI, Pydantic, MySQL Connector/Python |
| Database | MySQL, InnoDB, raw parameterized SQL and pooled connections |
| Security | scrypt password hashes, expiring signed JWTs, role enforcement |
| Testing | unittest, FastAPI TestClient, Node test runner, isolated MySQL checks |
| Local deployment | Uvicorn, compiled static UI, PowerShell startup scripts |

## Repository layout

```text
backend/
  app/                     API, SQL, services, validation, auth
  tests/                   Automated tests (some require a disposable DB)
  requirements.txt
  requirements-auth.txt
  .env.example             Non-secret configuration template
  run_offline_regression.py
frontend-v1/
  src/                     Active React application
  tests/
  package.json
  package-lock.json
database/
  schema-v1.sql            Schema only; no business records or credentials
deployment-local/
  Prepare-Release.ps1
  Start-Release.ps1
  release_runtime.py
  test_release_runtime.py
  README.md
```

The earlier prototype frontend, local manual recovery helpers, backup packages, generated builds, live data, and private settings are intentionally excluded.

## Development prerequisites

- Python 3.14 was used for the verified Windows installation.
- MySQL 8-compatible server with InnoDB and the collation used by the schema.
- Node.js 24 and npm were used for the verified frontend; use compatible versions for the locked dependencies.
- A restricted application MySQL account and a separately provisioned initial application administrator.
- Windows PowerShell for the local deployment launcher.

### Backend setup

For a new development setup, create a **new empty database** using an authorized MySQL administrator and import `database/schema-v1.sql` into that database only. The SQL creates tables, not a database, users or seed records. Do not import it into a populated database. Establish an application account with only the required schema permissions. Initial application administrator provisioning is a separate authorized bootstrap step; the original machine-specific bootstrap and test fixtures are not packaged with this repository. A fresh clone therefore requires that setup before login.

From the project root:

```powershell
cd backend
python -m venv venv
.\venv\Scripts\python.exe -m pip install -r requirements.txt -r requirements-auth.txt
Copy-Item .env.example .env
```

Edit your private `.env` with your actual database settings. For an existing installation, do not overwrite it. Never commit real credentials.

Set `STATIONERY_GST_PRICE_MODE` and `STATIONERY_SHOP_STATE_CODE` to the verified business configuration. The development server also requires a 64-character random hexadecimal `STATIONERY_AUTH_SECRET`. Generate the key locally without printing or committing it; retain it securely for stable sessions, and use persistent secret management outside development.

```powershell
# Example for a fresh development session, not the persistent release launcher:
$env:STATIONERY_AUTH_SECRET = .\venv\Scripts\python.exe -c "import secrets; print(secrets.token_hex(32))"
# Set the two GST environment variables to the actual configured values.
.\venv\Scripts\python.exe -m uvicorn app.main:app --host 127.0.0.1 --port 8001
```

### Frontend development

In another terminal from the project root:

```powershell
cd frontend-v1
npm ci
$env:BACKEND_ORIGIN = "http://127.0.0.1:8001"
npm run dev
```

Open http://127.0.0.1:5173/. The Vite proxy forwards relative /api calls to FastAPI.

### Tests

Run the named offline backend regression suite from backend:

```powershell
.\venv\Scripts\python.exe -B .\run_offline_regression.py
```

This uses the verified 326-test suite. Do not run unrestricted Python test discovery against the live database: test_database.py and test_categories.py include database integration operations. Use an isolated, separately backed-up test database for those tests.

From frontend-v1:

```powershell
npm ci
npm test
npm run build
```

### Local release

The verified Windows pilot serves the compiled frontend at
http://127.0.0.1:8001/shop/ and the API on the same origin.

Inspect deployment-local/README.md before use. The existing release launcher has a machine-specific MySQL server-identity guard and assumes the verified local account/database. Review and configure that guard for a **new** installation; never bypass it merely to silence a failure. Keep MySQL running and stop old development servers.

```powershell
cd deployment-local
powershell.exe -NoProfile -ExecutionPolicy RemoteSigned -File .\Prepare-Release.ps1
powershell.exe -NoProfile -ExecutionPolicy RemoteSigned -File .\Start-Release.ps1
```

Prepare is a one-time operation; subsequent starts require only Start-Release.ps1. Windows-user protected signing-key material and local release settings must not be committed. Neither LAN nor internet deployment is covered by this pilot.

## Data and security boundaries

- No real data, database dumps, credential material, recovery journals, or local environment files in Git.
- Treat MySQL as the source of truth for financial and stock calculations.
- Keep backups separately and verify restoration before business use.
- Rehearse populated historical data and off-device machine recovery when business records exist.
- Use HTTPS and a separate security/deployment review before exposing the application outside the local PC.

## Roadmap

Receipt/thermal printer support, barcode label printing, supplier and purchase management, expense/profit reporting, exports, scheduled backup automation and independently reviewed multi-user deployment.

Developed as a Python full-stack learning and software engineering project.
