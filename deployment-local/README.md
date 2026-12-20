# Stationery Billing — local Windows pilot release

This release packaging adds one-process startup, compiled frontend delivery, a persistent Windows-user-protected JWT signing key, stored non-secret GST settings, and read-only release smoke checks. It does NOT replace existing backend or frontend source files, create new business records, migrate schemas, delete test evidence, or change existing application passwords.

## Deployment boundary

- Single Windows PC, loopback only (127.0.0.1:8001); no Vite dev server during normal use.
- The UI is http://127.0.0.1:8001/shop/; the existing API home / and /api routes are preserved.
- It deliberately selects the known original database stationery_billing_db, verified MySQL server UUID 4a4979c9-cb01-11ef-9a16-d4d853e58395, and restricted stationery_app account; root is not used by the application.
- MySQL must already be running. The existing backend .env supplies the app account password; no database credentials are added to the release package.
- This is a local pilot, not a public/LAN deployment or certified fiscal/GST solution. The existing invoice numbering uses POS checkout references, not a validated statutory numbering sequence. Validate applicable invoice numbering, contents, rates, record retention, privacy and other business requirements before using actual customer transactions. No change to tax calculations, storage schema or numbering is part of this package.
- The new browser origin is different from port 5173. Resolve any pending/uncertain checkout or refund in the original frontend before switching. Never clear pending transaction evidence just to retry.
- Old test schemas and their locked users are retained, not silently dropped.

## Before release

1. Stop all confirmed original and test billing dev servers and close their browser tabs. Leave MySQL running. Ensure the retained test harness has exited.
2. Make a fresh database backup using your MySQL Workbench administrator connection: Server > Data Export > select ONLY stationery_billing_db, select Dump Structure and Data, export to a new self-contained SQL file outside the project. Include relevant routines/events/triggers if present. No writes during backup. Verify export completed without errors and record SHA256 with Get-FileHash. SQL backups contain sensitive business data and password hashes; keep them in protected storage with a separate protected off-device copy.
3. Plan a restore rehearsal to a newly created, separate database (not the original), reviewing the dump for explicit source-schema USE/CREATE/DROP statements or references before importing. Never import an unreviewed backup into the live database. A successful export alone does not prove recoverability. Compare the restored rows, schema, invoice/stock counts and ledger against the backup snapshot. This package does not automatically perform that restore or certify recovery.
4. Confirm 8001 is available; stop only the confirmed old process if occupied. Do not open firewall ports.

## Install

Download the ZIP and extract into a NEW directly adjacent project folder named deployment-local:
    
    E:\AIPro\stationery-billing\deployment-local

Do not put it inside backend or frontend-v1. In PowerShell:

    cd E:\AIPro\stationery-billing
    $zip = Join-Path $env:USERPROFILE "Downloads\stationery_local_release.zip"
    $release = Join-Path (Get-Location) "deployment-local"
    if (Test-Path -LiteralPath $release) { throw "Release folder already exists; do not overwrite it." }
    Expand-Archive -LiteralPath $zip -DestinationPath $release

Inspect the scripts before running them. If Windows marks them as downloaded files and your local policy permits, unblock only the reviewed Prepare-Release.ps1 and Start-Release.ps1 scripts. Do not relax system-wide execution policy. The commands below request RemoteSigned only for the child PowerShell process; organizational Group Policy takes precedence.

    cd $release
    powershell.exe -NoProfile -ExecutionPolicy RemoteSigned -File .\Prepare-Release.ps1

Enter the previously used GST price mode (inclusive or exclusive) and existing shop state code. Do not guess or change business tax decisions just to pass setup. The script runs the 12 existing frontend tests, builds into a fresh deployment-only folder using Vite's /shop/ base, validates generated assets, and writes non-secret release-config.json. The auth key is generated once and stored encrypted using Windows DPAPI (without an explicit encryption key) at:

    %LOCALAPPDATA%\StationeryBilling\auth-secret.dpapi

Existing protected key is retained. A first-time key generation means older sign-in sessions cannot be reused; sign in again. Do not share or copy plaintext signing keys, expose .env, commit credentials or publish backup files. The encrypted key is tied to your Windows user context; if that context changes, authorized key rotation and login again may be necessary. The launch scripts decrypt the key only into the process environment for the Python child. DPAPI does not protect a compromised Windows account or running process. If setup stops, inspect the output; do not delete config/key files blindly.

## Daily startup

From deployment-local:

    powershell.exe -NoProfile -ExecutionPolicy RemoteSigned -File .\Start-Release.ps1

This starts one local FastAPI/Uvicorn process. It checks the generated build and original DB identity with a read-only connection before initializing the application. It does not automatically start or modify the MySQL service. No Vite process is needed. Open ONLY:

    http://127.0.0.1:8001/shop/

Log in as the existing application administrator. Use Ctrl+C in the launch terminal to stop. For future launches use Start-Release.ps1, not Prepare-Release.ps1. If you see a database settings error, check the existing backend .env (never paste its secret contents). If the original application DB password was supplied through an environment variable, provide it securely in the launch session as before. The launcher refuses a wrong database or unexpected server/account rather than launching against an isolated test schema.

## Final local release checks

With the normal release running, use a separate PowerShell window:

    cd E:\AIPro\stationery-billing\deployment-local
    ..\backend\venv\Scripts\python.exe -B .\release_runtime.py smoke

Log in when prompted. This verifies API and compiled UI delivery, entry assets, protected endpoint rejection, real administrator authentication, original database health, products/customers, billing settings, dashboard and ledger reconciliation. It does not issue checkout/return/stock writes. Login does affect the in-memory login rate limiter; no business records are created.

Then check the actual browser login, Overview, Products, POS cart quote (do NOT submit a sale), Invoices, Inventory and Reports. Log out, stop the release, start it again and confirm login and routes work without setting GST or JWT variables manually. Do not make new purchases/returns/cancellations for the smoke test. The original baseline was 31 records, stock 678 and valuation INR 15710.00; if business records changed intentionally since then, compare to your current approved baseline rather than resetting the database.

If the release fails, stop it with Ctrl+C. Your original source and database remain available; restore the previous known backend/frontend start commands with their original settings. Do not overwrite original files, restore into the original DB, grant the app root rights, or re-use the isolated test schemas. Share sanitized error output.

## Release acceptance

- [ ] Fresh protected backup/export verified
- [ ] Independent restore rehearsal completed before real use
- [ ] Production build and release runtime tests passed
- [ ] Original DB identity verified under restricted account
- [ ] Live single-origin release smoke passed
- [ ] Browser sections and restart/login verified
- [ ] Real invoice numbering and other business/compliance requirements validated before actual shop operations

Additional integration check on the reviewed API app: original API home, four protected routes and real compiled assets passed with the database pool stubbed. Local verification here: 12 existing frontend tests passed, production Vite build under /shop/ passed, and 13 offline release runtime tests passed (route and static delivery using a test FastAPI app, simulated DB identity/permission tests, asset, config and host guards). The installed Windows PowerShell/DPAPI flows and actual original MySQL connection must be validated on the owner's PC. No claims of public-hosting or fiscal compliance are made.
