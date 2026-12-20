"""Local-only Stationery Billing launch and read-only release smoke checks."""
from __future__ import annotations

import argparse
from getpass import getpass
from html.parser import HTMLParser
import json
import os
from pathlib import Path
import re
import socket
import sys
from urllib.error import HTTPError
from urllib.request import Request, build_opener, ProxyHandler, HTTPRedirectHandler
from uuid import UUID

HOST, PORT = "127.0.0.1", 8001
DB_NAME, DB_USER = "stationery_billing_db", "stationery_app"
DB_UUID = "4a4979c9-cb01-11ef-9a16-d4d853e58395"
ORIGIN = f"http://{HOST}:{PORT}"


def require(ok, message):
    if not ok:
        raise RuntimeError(message)


class AssetParser(HTMLParser):
    def __init__(self):
        super().__init__()
        self.assets = []

    def handle_starttag(self, tag, attrs):
        attrs = dict(attrs)
        if tag == "script" and "src" in attrs:
            self.assets.append(attrs["src"])
        if tag == "link" and attrs.get("rel") in {"stylesheet", "modulepreload"}:
            self.assets.append(attrs.get("href", ""))


def assets_from_html(html):
    parser = AssetParser()
    parser.feed(html)
    require(parser.assets and any(x.endswith(".js") for x in parser.assets) and
            any(x.endswith(".css") for x in parser.assets), "Missing compiled JavaScript or CSS")
    require(all(re.fullmatch(r"/shop/assets/[A-Za-z0-9_.-]+\.(?:js|css)", x)
                for x in parser.assets), "Build must use local /shop/assets/ URLs")
    return parser.assets


def validate_build(dist):
    dist = Path(dist).resolve()
    index = dist / "index.html"
    require(index.is_file(), "Production index.html is missing")
    paths = assets_from_html(index.read_text(encoding="utf-8"))
    for item in paths:
        target = (dist / item.removeprefix("/shop/")).resolve()
        require(target.is_relative_to(dist) and target.is_file() and target.stat().st_size > 0,
                "Frontend asset missing or outside build")
    # Only serve the dedicated, generated build directory; never the backend or project root.
    allowed_suffixes = {".js", ".css", ".woff", ".woff2", ".png", ".jpg", ".jpeg", ".svg", ".webp", ".ico"}
    for p in dist.rglob("*"):
        require(not (p.is_symlink() or (hasattr(p, "is_junction") and p.is_junction()) or p.name.startswith(".")),
                "Unexpected file type or link in generated build")
        rel = p.relative_to(dist)
        if p.is_file() and rel.as_posix() != "index.html":
            require(rel.parts[0] == "assets" and p.suffix.lower() in allowed_suffixes,
                    "Unexpected file type in generated build")
    return paths


def configure_app(app, dist):
    from starlette.middleware.trustedhost import TrustedHostMiddleware
    from starlette.staticfiles import StaticFiles

    validate_build(dist)
    require(not any(getattr(route, "path", "") in {"/shop", "/shop/"} for route in app.routes),
            "Shop mount already registered")
    app.add_middleware(TrustedHostMiddleware, allowed_hosts=[HOST, "localhost"])

    @app.middleware("http")
    async def local_headers(request, call_next):
        response = await call_next(request)
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["X-Frame-Options"] = "DENY"
        response.headers["Referrer-Policy"] = "no-referrer"
        if request.url.path.startswith("/api") or "text/html" in response.headers.get("content-type", ""):
            response.headers["Cache-Control"] = "no-store"
        return response

    app.mount("/shop", StaticFiles(directory=str(Path(dist).resolve()), html=True), name="shop")
    return app


def apply_local_environment():
    mode = os.environ.get("STATIONERY_GST_PRICE_MODE", "").strip().lower()
    state = os.environ.get("STATIONERY_SHOP_STATE_CODE", "").strip()
    require(mode in {"inclusive", "exclusive"} and
            re.fullmatch(r"[0-9]{2}", state) and state != "00", "Existing GST configuration required")
    require(re.fullmatch(r"[0-9a-fA-F]{64}", os.environ.get("STATIONERY_AUTH_SECRET", "")),
            "Persistent authentication key required")
    # Deliberately override inherited test schema, account and proxy origin.
    os.environ.update(DB_HOST=HOST, DB_PORT="3306", DB_NAME=DB_NAME, DB_USER=DB_USER,
                      FRONTEND_ORIGIN=ORIGIN)


def ensure_port():
    with socket.socket() as probe:
        try:
            probe.bind((HOST, PORT))
        except OSError:
            raise RuntimeError(f"Port {PORT} is occupied. Stop the confirmed old billing server; no process was killed.") from None


def verify_database(settings):
    import mysql.connector
    require(str(settings.db_host) == HOST and int(settings.db_port) == 3306 and
            settings.db_name == DB_NAME and settings.db_user == DB_USER, "Unexpected application database settings")
    conn = mysql.connector.connect(host=HOST, port=3306, user=DB_USER,
                                   password=settings.db_password.get_secret_value(), database=DB_NAME,
                                   connection_timeout=5, autocommit=True)
    try:
        conn.start_transaction(readonly=True, isolation_level="REPEATABLE READ")
        with conn.cursor() as cursor:
            cursor.execute("SELECT DATABASE(), @@server_uuid, @@port, CURRENT_USER()")
            database, server, port, account = cursor.fetchone()
            require(database == DB_NAME and str(UUID(server)) == DB_UUID and port == 3306 and
                    account.split("@", 1)[0] == DB_USER, "MySQL identity or account did not match verified original")
            cursor.execute("SELECT COUNT(*) FROM users WHERE role='admin' AND is_active=1")
            require(cursor.fetchone()[0] > 0, "No active administrators")
        conn.rollback()
    finally:
        conn.close()
    print("PASS: Original database, restricted application account and active administrator verified", flush=True)


def serve(backend, dist):
    ensure_port()
    validate_build(dist)
    require((backend / "app" / "main.py").is_file(), "Backend directory not found")
    apply_local_environment()
    os.chdir(backend)
    sys.path.insert(0, str(backend))
    try:
        from app.config import settings
    except Exception:
        raise RuntimeError("Unable to load backend settings. Verify your existing backend .env and database password.") from None
    verify_database(settings)
    from app.main import app
    import uvicorn
    configure_app(app, dist)
    print(f"Local pilot release: {ORIGIN}/shop/", flush=True)
    print("One backend process; no Vite server required. Ctrl+C to stop.", flush=True)
    uvicorn.run(app, host=HOST, port=PORT, workers=1, reload=False, proxy_headers=False,
                access_log=False)


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def smoke():
    opener = build_opener(ProxyHandler({}), NoRedirect())

    def request(path, data=None, token=None, status=200):
        require(path.startswith("/") and not path.startswith("//"), "Invalid smoke path")
        headers = {"Accept": "application/json, text/html, */*"}
        if token:
            headers["Authorization"] = "Bearer " + token
        if data is not None:
            headers["Content-Type"] = "application/json"
        req = Request(ORIGIN + path, data=json.dumps(data).encode() if data is not None else None,
                      headers=headers)
        try:
            with opener.open(req, timeout=20) as res:
                code, body, hdr = res.status, res.read(), dict(res.headers.items())
        except HTTPError as err:
            code, body, hdr = err.code, err.read(), dict(err.headers.items())
        require(code == status, f"{path}: expected HTTP {status}, received {code}")
        return body, {k.lower(): v for k, v in hdr.items()}

    def api(path, **kwargs):
        return json.loads(request(path, **kwargs)[0])

    root = api("/")
    require(root.get("status") == "running", "Unexpected backend home")
    body, headers = request("/shop/")
    require(headers.get("cache-control") == "no-store" and
            headers.get("x-content-type-options") == "nosniff", "Release response headers missing")
    for asset in assets_from_html(body.decode("utf-8")):
        content, hdr = request(asset)
        require(content and ("javascript" in hdr.get("content-type", "") if asset.endswith(".js")
                             else "text/css" in hdr.get("content-type", "")), "Invalid frontend asset response")
    print("PASS: API home, production UI, asset delivery and release headers")
    request("/api/products", status=401)
    print("PASS: Business API rejects unauthenticated access")
    username = input("Application administrator username: ").strip()
    password = getpass("Application administrator password (hidden): ")
    login = api("/api/auth/login", data={"username": username, "password": password})
    require(login["user"]["role"] == "admin" and login["user"]["is_active"], "Active administrator required")
    token = login["access_token"]
    me = api("/api/auth/me", token=token)
    require(me["id"] == login["user"]["id"], "Current user mismatch")
    health = api("/api/health", token=token)
    require(health["database_name"] == DB_NAME, "Wrong live database")
    print("PASS: Real authentication, token and original database health")
    config = api("/api/billing/config", token=token)
    expected_config = json.loads(Path(__file__).with_name("release-config.json").read_text(encoding="utf-8-sig"))
    require(config.get("price_mode") == expected_config["price_mode"] and
            config.get("shop_state_code") == expected_config["state_code"] and config.get("currency") == "INR",
            "Live billing settings do not match saved release configuration")
    api("/api/products?page_size=1", token=token)
    api("/api/customers?page_size=1", token=token)
    api("/api/reports/dashboard", token=token)
    reconciliation = api("/api/inventory/reconciliation?page_size=100", token=token)
    require(reconciliation["mismatched_products"] == 0, "Stock ledger mismatch")
    stock = api("/api/inventory/summary", token=token)
    print("PASS: Products, customers, billing configuration, dashboard and ledger")
    print("Inventory stock:", stock["total_stock"])
    print("Inventory valuation:", stock["inventory_valuation"])
    print("LOCAL RELEASE SMOKE CHECKS PASSED — NO BUSINESS RECORD WRITES")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=("check-build", "serve", "smoke"))
    parser.add_argument("--backend", type=Path)
    parser.add_argument("--dist", type=Path)
    args = parser.parse_args()
    try:
        if args.action == "smoke":
            smoke()
        elif args.action == "check-build":
            require(args.dist is not None, "Build directory required")
            print("PASS: Production build and all entry assets verified", len(validate_build(args.dist)))
        else:
            require(args.backend is not None and args.dist is not None, "Backend and build directories required")
            serve(args.backend.resolve(), args.dist.resolve())
    except Exception as exc:
        print("RELEASE STOPPED:", str(exc) if isinstance(exc, RuntimeError) else type(exc).__name__,
              f"(errno {exc.errno})" if getattr(exc, "errno", None) is not None else "", file=sys.stderr)
        raise SystemExit(1) from None


if __name__ == "__main__":
    main()
