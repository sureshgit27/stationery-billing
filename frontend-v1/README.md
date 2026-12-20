# Stationery Billing — React frontend v1

A responsive, authenticated shop workspace for the completed FastAPI backend.
This is a local development release, not a production deployment.

## Start (Windows PowerShell)

Requirements: Node.js 20.19+ or 22.12+ (22 LTS or a newer supported LTS preferred),
npm, and the existing working backend virtual environment/MySQL configuration.
The package includes a dependency lockfile.

From your new frontend-v1 folder:

```powershell
node -v
npm ci
npm test
npm run build
npm run dev
```

Keep the existing backend running in a separate terminal:

```powershell
cd E:\AIPro\stationery-billing\backend
.\venv\Scripts\Activate.ps1
# If using a new PowerShell terminal, load your existing backend configuration
# and environment variables exactly as in earlier MySQL checks.
python -m uvicorn app.main:app --host 127.0.0.1 --port 8000
```

Open http://127.0.0.1:5173. The Vite development proxy forwards /api to port
8000, avoiding cross-origin configuration changes. For a different local backend
port, copy .env.example to .env.local and edit BACKEND_ORIGIN. No credentials
belong in frontend environment files. Production hosting requires a separate
HTTPS deployment and same-origin /api reverse proxy; vite preview is not a
production server.

## Screens / permissions

* Login and change password; administrator/cashier navigation.
* Dashboard, products/categories/bulk selling units, customers, inventory ledger
  and stock changes, POS checkout, invoice history and printable operational
  receipt, item returns/cancellation, reports, staff accounts.
* Cashiers may read catalog and create customers/sales; administrative mutations,
  refunds, inventory, reporting and account management remain admin-only.
  The server enforces the actual authorization, not the frontend menu.

## First local acceptance test — no business writes

Sign in with the existing administrator account. Open the dashboard (31 database
records, 678 stock, INR 15710 valuation at the last verified baseline), products
(10), customers (2), inventory and reports. On the POS screen search for a known
SKU, add a base unit or bulk unit, enter a quantity and observe the server quote.
Do **not** click Complete sale during this read-only test. Do not save master,
stock or return edits. Logout and confirm the sign-in screen appears.
Test actual committed sale/refund flows later on a disposable test database
with backup and separate explicit approval.

## Transaction safety

The backend is authoritative for stock, tax, rounding, discounts, amounts and
permission. Quotes are refreshed on cart edits; checkout includes the current
quote digest. Tender inputs use integer paise validation.

An unresolved checkout/return stores the original UUID in localStorage, scoped
to the user and operation. Use a single active POS tab per cashier. On timeout
or uncertain response, check the saved record by its original UUID, or repeat
the same request while still on that screen; never create a new payment/return
until the original is reconciled. The complete payload is memory-only. A page
reload requires sign-in again and lookup by the retained UUID. Only clear the
unresolved ID manually after an administrator has verified that no transaction
exists AND no request can still commit. Do not clear browser data during an
unresolved transaction. Do not navigate away or log out during submission.
Unsaved carts are not persisted. Stock changes use expected current stock and
last movement ID; refresh and check the ledger after any uncertain stock write.

Access tokens are kept in memory, not persistent browser storage. No credentials
or payment details are put in localStorage. Tokens are cleared on sign-out or on
an authenticated 401 response.

## Testing

npm test: 12 domain/guard tests. npm run build: production bundle compilation.
Optional browser tests: with Python Playwright installed and local Vite running
on port 5173, execute `python qa/browser_smoke.py`. Install Chromium via
Playwright if necessary or set CHROMIUM_EXECUTABLE to a compatible binary.
Every /api request is intercepted by the mock handler. Do not interpret these
mocked tests as MySQL integration. Screenshots are optional (SAVE_SMOKE_SCREENSHOTS=1).

Limitations: checkout, returns, reporting and inventory rely on existing API
contracts. Refunds are recorded, not external payouts. Credit settlement,
counter receipt printer integration, statutory tax invoice/credit note details,
production deployment, and final full-stack committed transaction tests remain
separate tasks. Receipt print uses the browser print dialog.
