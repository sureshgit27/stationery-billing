import os
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace, ModuleType
from unittest import TestCase, mock, main
from contextlib import asynccontextmanager
import sys
from fastapi import FastAPI, HTTPException
from fastapi.testclient import TestClient

import release_runtime as r


class ReleaseTests(TestCase):
    def setUp(self):
        self.tmp = TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.dist = Path(self.tmp.name)
        (self.dist / "assets").mkdir()
        (self.dist / "index.html").write_text(
            '<script type="module" src="/shop/assets/a.js"></script>'
            '<link rel="stylesheet" href="/shop/assets/a.css">', encoding="utf-8")
        (self.dist / "assets/a.js").write_text("console.log('release')", encoding="utf-8")
        (self.dist / "assets/a.css").write_text("body{}", encoding="utf-8")

    def test_valid_build(self):
        self.assertEqual(len(r.validate_build(self.dist)), 2)

    def test_wrong_base(self):
        (self.dist / "index.html").write_text('<script src="/assets/a.js"></script><link rel="stylesheet" href="/assets/a.css">')
        with self.assertRaisesRegex(RuntimeError, "local /shop"):
            r.validate_build(self.dist)

    def test_missing_asset(self):
        (self.dist / "assets/a.js").unlink()
        with self.assertRaisesRegex(RuntimeError, "asset missing"):
            r.validate_build(self.dist)

    def test_reject_secret_file(self):
        (self.dist / ".env").write_text("SECRET=example")
        with self.assertRaisesRegex(RuntimeError, "Unexpected file"):
            r.validate_build(self.dist)

    def test_reject_external_script(self):
        with self.assertRaises(RuntimeError):
            r.assets_from_html('<script src="https://example.com/a.js"></script><link rel="stylesheet" href="/shop/assets/a.css">')

    def test_release_routes_and_headers(self):
        started = []
        @asynccontextmanager
        async def lifespan(app):
            started.append(True)
            yield
            started.append(False)

        app = FastAPI(lifespan=lifespan)
        @app.get("/")
        def home():
            return {"status": "running"}
        @app.get("/api/products")
        def products():
            raise HTTPException(401)
        r.configure_app(app, self.dist)
        with TestClient(app, base_url="http://127.0.0.1:8001") as c:
            self.assertEqual(started, [True])
            self.assertEqual(c.get("/").json(), {"status": "running"})
            self.assertEqual(c.get("/api/products").status_code, 401)
            self.assertEqual(c.get("/api/products").headers["cache-control"], "no-store")
            self.assertEqual(c.get("/shop/").status_code, 200)
            self.assertEqual(c.get("/shop/").headers["cache-control"], "no-store")
            self.assertEqual(c.get("/shop/assets/a.js").status_code, 200)
            self.assertIn("javascript", c.get("/shop/assets/a.js").headers["content-type"])
            self.assertEqual(c.get("/shop/assets/a.css").headers["x-content-type-options"], "nosniff")
            self.assertEqual(c.get("/shop/unknown").status_code, 404)
            self.assertEqual(c.get("/shop/", headers={"host": "untrusted.example"}).status_code, 400)
            self.assertEqual(c.get("/api/does-not-exist").status_code, 404)
        self.assertEqual(started, [True, False])

    def test_duplicate_mount(self):
        app = FastAPI()
        r.configure_app(app, self.dist)
        with self.assertRaisesRegex(RuntimeError, "already registered"):
            r.configure_app(app, self.dist)

    @mock.patch.dict(os.environ, {"STATIONERY_GST_PRICE_MODE":"inclusive", "STATIONERY_SHOP_STATE_CODE":"33",
                                  "STATIONERY_AUTH_SECRET":"ab"*32, "DB_NAME":"stationerybillinge2e",
                                  "DB_USER":"sbe2e", "DB_HOST":"example.com"})
    def test_original_database_env(self):
        r.apply_local_environment()
        self.assertEqual(os.environ["DB_NAME"], r.DB_NAME)
        self.assertEqual(os.environ["DB_USER"], r.DB_USER)
        self.assertEqual(os.environ["DB_HOST"], "127.0.0.1")
        self.assertEqual(os.environ["FRONTEND_ORIGIN"], r.ORIGIN)

    @mock.patch.dict(os.environ, {"STATIONERY_GST_PRICE_MODE":"", "STATIONERY_SHOP_STATE_CODE":"33",
                                  "STATIONERY_AUTH_SECRET":"ab"*32})
    def test_missing_gst(self):
        with self.assertRaisesRegex(RuntimeError, "GST"):
            r.apply_local_environment()

    @mock.patch.dict(os.environ, {"STATIONERY_GST_PRICE_MODE":"exclusive", "STATIONERY_SHOP_STATE_CODE":"33",
                                  "STATIONERY_AUTH_SECRET":""})
    def test_missing_auth(self):
        with self.assertRaisesRegex(RuntimeError, "authentication"):
            r.apply_local_environment()

    def fake_mysql(self, identity):
        mysql = ModuleType("mysql")
        connector = ModuleType("mysql.connector")
        mysql.connector = connector
        conn = mock.MagicMock()
        cur = conn.cursor.return_value.__enter__.return_value
        cur.fetchone.side_effect = [identity, (1,)]
        connector.connect = mock.Mock(return_value=conn)
        self.addCleanup(mock.patch.stopall)
        mock.patch.dict(sys.modules, {"mysql":mysql,"mysql.connector":connector}).start()
        settings = SimpleNamespace(db_name=r.DB_NAME, db_host=r.HOST, db_port=3306, db_user=r.DB_USER,
                                    db_password=SimpleNamespace(get_secret_value=lambda:"dummy"))
        return settings, connector, conn

    def test_db_preflight_uses_read_only_transaction(self):
        s, connector, conn = self.fake_mysql((r.DB_NAME, r.DB_UUID, 3306, r.DB_USER+"@localhost"))
        r.verify_database(s)
        conn.start_transaction.assert_called_once_with(readonly=True,isolation_level="REPEATABLE READ")
        conn.rollback.assert_called_once()
        conn.close.assert_called_once()
        self.assertEqual(connector.connect.call_args.kwargs["user"], r.DB_USER)

    def test_wrong_server_stops(self):
        s, connector, conn = self.fake_mysql((r.DB_NAME, "11111111-1111-1111-1111-111111111111", 3306, r.DB_USER+"@localhost"))
        with self.assertRaisesRegex(RuntimeError, "identity"):
            r.verify_database(s)
        conn.close.assert_called_once()

    def test_test_schema_stops_before_connecting(self):
        s, connector, conn = self.fake_mysql((r.DB_NAME, r.DB_UUID, 3306, r.DB_USER+"@localhost"))
        s.db_name = "stationerybillinge2e"
        with self.assertRaisesRegex(RuntimeError, "Unexpected"):
            r.verify_database(s)
        connector.connect.assert_not_called()


if __name__ == "__main__":
    main()
