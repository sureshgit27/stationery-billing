"""Auth security and authorization tests; real scrypt/JWT, mocked database."""
import os
import time
import unittest
from datetime import datetime, timezone
from unittest.mock import MagicMock, patch

import jwt
from fastapi.testclient import TestClient
from mysql.connector import Error

from app import security, user_crud as users
from app.auth_schemas import UserCreate, UserListResponse, UserResponse
from app.database import QueryResult, get_db_connection
from app.main import app

TEST_SECRET = "ab" * 32
PASSWORD = "A long test password!"
NOW = datetime(2026, 12, 18, 12)
ADMIN = {"id": 1, "username": "admin-test", "role": "admin", "is_active": True, "created_at": NOW}
CASHIER = {"id": 2, "username": "cashier-test", "role": "cashier", "is_active": True, "created_at": NOW}
LOGIN = "/api/auth/login"
USERS = "/api/users"


class TestPasswordAndTokens(unittest.TestCase):
    def setUp(self):
        self.enterContext(patch.dict(os.environ, {"STATIONERY_AUTH_SECRET": TEST_SECRET}))

    def test_password_hash_salt_and_verification(self):
        first = security.hash_password(PASSWORD)
        second = security.hash_password(PASSWORD)
        self.assertNotEqual(first, second)
        self.assertNotIn(PASSWORD, first)
        self.assertLessEqual(len(first), 255)
        self.assertTrue(security.verify_password(PASSWORD, first))
        self.assertFalse(security.verify_password("incorrect", first))

    def test_password_whitespace_is_significant(self):
        model = UserCreate(username=" Admin-Test ", password=" " + PASSWORD + " ")
        self.assertEqual(model.username, "admin-test")
        actual = model.password.get_secret_value()
        self.assertEqual(actual, " " + PASSWORD + " ")
        hashed = security.hash_password(actual)
        self.assertFalse(security.verify_password(PASSWORD, hashed))
        self.assertTrue(security.verify_password(actual, hashed))

    def test_missing_and_corrupt_hashes_reject(self):
        self.assertFalse(security.verify_password(PASSWORD, None))
        self.assertFalse(security.verify_password(PASSWORD, "scrypt$999999999$8$3$bad$bad"))

    def test_short_password_hash_rejected(self):
        with self.assertRaises(ValueError):
            security.hash_password("short")

    def test_token_signed_claims_and_no_hash(self):
        row = {**ADMIN, "password_hash": "test-hash"}
        token = security.create_access_token(row)
        claims = security.decode_access_token(token)
        self.assertEqual(claims["sub"], "1")
        self.assertEqual(claims["role"], "admin")
        self.assertEqual(claims["exp"] - claims["iat"], 1800)
        self.assertNotIn("password_hash", claims)
        self.assertNotIn(row["password_hash"], claims.values())
        self.assertEqual(claims["cv"], security.credential_version(row["password_hash"], security.signing_key()))

    def test_invalid_signature_rejected(self):
        token = security.create_access_token({**ADMIN, "password_hash": "test"})
        with patch.dict(os.environ, {"STATIONERY_AUTH_SECRET": "cd" * 32}):
            with self.assertRaises(security.InvalidAccessToken):
                security.decode_access_token(token)

    def test_expired_wrong_audience_missing_claim_rejected(self):
        token = security.create_access_token({**ADMIN, "password_hash": "test"})
        base = security.decode_access_token(token)
        for changes in ({"exp": int(time.time()) - 1}, {"aud": "other"}, {"iss": "other"},
                        {"sub": "0"}, {"sub": "18446744073709551616"}, {"role": "owner"}):
            signed = jwt.encode({**base, **changes}, security.signing_key(), algorithm="HS256")
            with self.assertRaises(security.InvalidAccessToken):
                security.decode_access_token(signed)
        del base["exp"]
        with self.assertRaises(security.InvalidAccessToken):
            security.decode_access_token(jwt.encode(base, security.signing_key(), algorithm="HS256"))

    def test_none_algorithm_and_oversize_token_rejected(self):
        unsigned = jwt.encode({"sub": "1"}, key="", algorithm="none")
        for token in (unsigned, "x" * 4097, "broken-token"):
            with self.assertRaises(security.InvalidAccessToken):
                security.decode_access_token(token)

    def test_invalid_secret_fails_closed(self):
        for secret in ("", "short", "z" * 64):
            with patch.dict(os.environ, {"STATIONERY_AUTH_SECRET": secret}):
                with self.assertRaises(security.SecurityConfigurationError):
                    security.validate_auth_configuration()

    def test_rate_limiter_bounded_and_expires(self):
        limiter = security.LoginLimiter(window=60, capacity=50)
        with patch("app.security.time.monotonic", return_value=100):
            self.assertTrue(all(limiter.allow("test", "127.0.0.1") for _ in range(5)))
            self.assertFalse(limiter.allow("test", "127.0.0.2"))
        with patch("app.security.time.monotonic", return_value=161):
            self.assertTrue(limiter.allow("test", "127.0.0.1"))
        tiny = security.LoginLimiter(capacity=3)
        self.assertTrue(tiny.allow("test", "ip"))
        self.assertFalse(tiny.allow("other", "ip"))


class TestAuthenticationAPI(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.hashed = security.hash_password(PASSWORD)

    def setUp(self):
        self.enterContext(patch.dict(os.environ, {"STATIONERY_AUTH_SECRET": TEST_SECRET}))
        self.enterContext(patch("app.main.initialize_pool"))
        self.enterContext(patch("app.security.login_limiter", security.LoginLimiter()))
        originals = app.dependency_overrides.copy()
        self.addCleanup(self.restore_overrides, originals)
        self.connection = MagicMock()
        self.connection.in_transaction = False

        def start(*args, **kwargs):
            self.assertFalse(self.connection.in_transaction)
            self.connection.in_transaction = True

        def end():
            self.assertTrue(self.connection.in_transaction)
            self.connection.in_transaction = False

        self.connection.start_transaction.side_effect = start
        self.connection.commit.side_effect = end
        self.connection.rollback.side_effect = end
        app.dependency_overrides[get_db_connection] = lambda: self.connection
        self.client = self.enterContext(TestClient(app))

        self.admin = {**ADMIN, "password_hash": self.hashed}
        self.cashier = {**CASHIER, "password_hash": self.hashed}
        self.lookup_login = self.enterContext(patch("app.user_crud.get_user_by_username", return_value=self.admin))
        self.credentials = self.enterContext(patch("app.user_crud.get_user_credentials", return_value=self.admin))
        self.lock_admins = self.enterContext(patch("app.user_crud.lock_active_admin_ids", return_value={1}))
        self.lock_user = self.enterContext(patch("app.user_crud.lock_user", return_value=self.cashier))
        self.get_public = self.enterContext(patch("app.user_crud.get_public_user", return_value=CASHIER))
        self.insert = self.enterContext(patch("app.user_crud.insert_user", return_value=2))
        self.update = self.enterContext(patch("app.user_crud.update_user"))
        self.deactivate = self.enterContext(patch("app.user_crud.deactivate_user"))
        self.admin_headers = self.headers(self.admin)
        self.cashier_headers = self.headers(self.cashier)

    def restore_overrides(self, originals):
        app.dependency_overrides.clear()
        app.dependency_overrides.update(originals)

    def headers(self, row):
        return {"Authorization": "Bearer " + security.create_access_token(row)}

    def test_public_home_but_all_business_routes_require_token(self):
        self.assertEqual(self.client.get("/").status_code, 200)
        for path in ("/api/products", "/api/categories", "/api/customers", "/api/products/1/units",
                     "/api/product-units/lookup?sku=X", "/api/users", "/api/auth/me", "/api/health"):
            with self.subTest(path=path):
                response = self.client.get(path)
                self.assertEqual(response.status_code, 401, response.text)
                self.assertEqual(response.headers["www-authenticate"], "Bearer")
        self.credentials.assert_not_called()

    def test_login_success_and_no_password_leak(self):
        response = self.client.post(LOGIN, json={"username": " ADMIN-TEST ", "password": PASSWORD})
        self.assertEqual(response.status_code, 200, response.text)
        data = response.json()
        self.assertEqual(data["user"]["role"], "admin")
        self.assertEqual(data["token_type"], "bearer")
        self.assertEqual(data["expires_in"], 1800)
        self.assertEqual(response.headers["cache-control"], "no-store")
        self.assertNotIn("password_hash", response.text)
        self.assertNotIn(PASSWORD, response.text)
        self.assertEqual(security.decode_access_token(data["access_token"])["sub"], "1")

    def test_login_wrong_unknown_and_inactive_generic_failure(self):
        results = []
        for row, password in ((self.admin, "wrong"), (None, PASSWORD),
                              ({**self.admin, "is_active": False}, PASSWORD)):
            self.lookup_login.return_value = row
            response = self.client.post(LOGIN, json={"username": "admin-test", "password": password})
            results.append((response.status_code, response.json()))
        self.assertEqual(results, [(401, {"detail": "Invalid username or password"})] * 3)

    def test_login_throttle(self):
        with patch("app.security.verify_password", return_value=False):
            for _ in range(5):
                self.assertEqual(self.client.post(LOGIN, json={"username": "admin-test", "password": "wrong"}).status_code, 401)
            response = self.client.post(LOGIN, json={"username": "admin-test", "password": "wrong"})
            self.assertEqual(response.status_code, 429)
            self.assertEqual(response.headers["retry-after"], "60")

    def test_validation_never_echoes_password(self):
        marker = "private-short"
        response = self.client.post(USERS, headers=self.admin_headers,
                                    json={"username": "new-user", "password": marker})
        self.assertEqual(response.status_code, 422)
        self.assertNotIn(marker, response.text)
        self.assertNotIn('"input"', response.text)
        self.insert.assert_not_called()

    def test_me_accepts_real_token_and_returns_public_profile(self):
        response = self.client.get("/api/auth/me", headers=self.admin_headers)
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["username"], "admin-test")
        self.assertNotIn("password_hash", response.json())

    def test_invalid_or_expired_token_rejected(self):
        response = self.client.get("/api/auth/me", headers={"Authorization": "Bearer not-a-jwt"})
        self.assertEqual(response.status_code, 401)
        self.credentials.assert_not_called()

    def test_missing_inactive_changed_role_or_password_token_rejected(self):
        for row in (None, {**self.admin, "is_active": False},
                    {**self.admin, "role": "cashier"}, {**self.admin, "password_hash": "new hash"}):
            self.credentials.return_value = row
            self.assertEqual(self.client.get("/api/auth/me", headers=self.admin_headers).status_code, 401)

    def test_cashier_cannot_administer_users_or_catalog(self):
        self.credentials.return_value = self.cashier
        for method, path, body in (
            ("GET", USERS, None), ("POST", USERS, {"username": "x", "password": PASSWORD}),
            ("POST", "/api/products", {}), ("DELETE", "/api/categories/1", None),
            ("PUT", "/api/products/1/units/1", {}), ("DELETE", "/api/customers/1", None),
            ("PUT", "/api/customers/1", {"is_active": False}), ("GET", "/api/health", None),
        ):
            self.assertEqual(self.client.request(method, path, json=body, headers=self.cashier_headers).status_code, 403)
        self.insert.assert_not_called()

    @patch("app.crud.get_categories", return_value=[])
    def test_cashier_can_read_catalog(self, read):
        self.credentials.return_value = self.cashier
        self.assertEqual(self.client.get("/api/categories", headers=self.cashier_headers).status_code, 200)
        read.assert_called_once()

    @patch("app.services.customer_service.create_customer")
    def test_cashier_can_create_customer(self, create):
        self.credentials.return_value = self.cashier
        create.return_value = dict(id=9, name="Buyer", phone=None, gstin=None, address=None,
                                   state_code=None, is_active=True, created_at=None)
        self.assertEqual(self.client.post("/api/customers", headers=self.cashier_headers, json={"name": "Buyer"}).status_code, 201)
        create.assert_called_once()

    @patch("app.user_crud.list_users")
    def test_admin_user_list_is_public_fields_only(self, listing):
        listing.return_value = UserListResponse(total=1, page=1, page_size=20, total_pages=1,
                                               has_next=False, has_previous=False, users=[ADMIN])
        response = self.client.get(USERS, headers=self.admin_headers)
        self.assertEqual(response.status_code, 200)
        self.assertNotIn("password_hash", response.text)
        self.connection.rollback.assert_called_once()

    def test_admin_create_user_hashes_password_and_commits(self):
        response = self.client.post(USERS, headers=self.admin_headers, json={
            "username": "cashier-test", "password": PASSWORD, "role": "cashier"
        })
        self.assertEqual(response.status_code, 201, response.text)
        _, username, hashed, role, active = self.insert.call_args.args
        self.assertEqual((username, role, active), ("cashier-test", "cashier", True))
        self.assertNotEqual(hashed, PASSWORD)
        self.assertTrue(security.verify_password(PASSWORD, hashed))
        self.assertNotIn("password_hash", response.text)
        self.connection.commit.assert_called_once()

    @patch("app.security.hash_password", return_value="test-hash")
    def test_duplicate_username_conflict_rolls_back(self, _):
        self.insert.side_effect = Error(msg="private duplicate", errno=1062)
        response = self.client.post(USERS, headers=self.admin_headers, json={"username": "cashier-test", "password": PASSWORD})
        self.assertEqual(response.status_code, 409)
        self.assertNotIn("private duplicate", response.text)
        self.connection.rollback.assert_called_once()
        self.connection.commit.assert_not_called()

    def test_admin_edit_rechecks_live_admin_status(self):
        self.lock_admins.return_value = {3}
        self.assertEqual(self.client.put(USERS + "/2", headers=self.admin_headers, json={"role": "admin"}).status_code, 403)
        self.update.assert_not_called()
        self.connection.rollback.assert_called_once()

    def test_last_admin_cannot_be_demoted_or_deactivated(self):
        self.lock_user.return_value = self.admin
        self.assertEqual(self.client.put(USERS + "/1", headers=self.admin_headers, json={"role": "cashier"}).status_code, 409)
        self.assertEqual(self.client.delete(USERS + "/1", headers=self.admin_headers).status_code, 409)
        self.update.assert_not_called()
        self.deactivate.assert_not_called()
        self.assertEqual(self.connection.rollback.call_count, 2)
        self.connection.commit.assert_not_called()

    def test_admin_can_deactivate_cashier(self):
        self.assertEqual(self.client.delete(USERS + "/2", headers=self.admin_headers).status_code, 204)
        self.deactivate.assert_called_once_with(self.connection, 2)
        self.connection.commit.assert_called_once()

    def test_reactivation_requires_new_password(self):
        self.lock_user.return_value = {**self.cashier, "is_active": False}
        self.assertEqual(self.client.put(USERS + "/2", headers=self.admin_headers, json={"is_active": True}).status_code, 409)
        self.update.assert_not_called()

    @patch("app.security.hash_password", return_value="new-hash")
    def test_reactivate_with_password_changes_credential(self, _):
        self.lock_user.return_value = {**self.cashier, "is_active": False}
        self.assertEqual(self.client.put(USERS + "/2", headers=self.admin_headers, json={"is_active": True, "password": "A different long password"}).status_code, 200)
        self.update.assert_called_once_with(self.connection, 2, {"is_active": True, "password_hash": "new-hash"})

    @patch("app.security.hash_password", return_value="new-hash")
    def test_change_password_requires_current_and_invalidates_token(self, _):
        self.lock_user.return_value = self.admin
        response = self.client.post("/api/auth/change-password", headers=self.admin_headers,
                                    json={"current_password": PASSWORD, "new_password": "A different long password"})
        self.assertEqual(response.status_code, 204, response.text)
        self.update.assert_called_once_with(self.connection, 1, {"password_hash": "new-hash"})
        self.credentials.return_value = {**self.admin, "password_hash": "new-hash"}
        self.assertEqual(self.client.get("/api/auth/me", headers=self.admin_headers).status_code, 401)

    @patch("app.security.hash_password", return_value="new-hash")
    def test_wrong_current_password_rolls_back(self, _):
        self.lock_user.return_value = self.admin
        response = self.client.post("/api/auth/change-password", headers=self.admin_headers,
                                    json={"current_password": "wrong", "new_password": "A different long password"})
        self.assertEqual(response.status_code, 401)
        self.update.assert_not_called()
        self.connection.rollback.assert_called_once()

    def test_auth_read_rolled_back_before_protected_write(self):
        def read_credentials(*_):
            self.connection.in_transaction = True
            return self.admin
        self.credentials.side_effect = read_credentials
        response = self.client.delete(USERS + "/2", headers=self.admin_headers)
        self.assertEqual(response.status_code, 204)
        self.connection.rollback.assert_called_once()
        self.connection.start_transaction.assert_called_once()
        self.connection.commit.assert_called_once()
        self.assertFalse(self.connection.in_transaction)


class TestUserSQL(unittest.TestCase):
    def setUp(self):
        self.connection = MagicMock()
        self.connection.in_transaction = True

    @patch("app.user_crud.fetch_one", return_value=ADMIN)
    def test_public_query_excludes_hash(self, fetch):
        users.get_public_user(self.connection, 1)
        self.assertNotIn("password_hash", fetch.call_args.args[1])
        self.assertEqual(fetch.call_args.args[2], (1,))

    @patch("app.user_crud.fetch_one", return_value=ADMIN)
    def test_login_query_parameterizes_username(self, fetch):
        raw = "x' OR 1=1"
        users.get_user_by_username(self.connection, raw)
        _, query, params = fetch.call_args.args
        self.assertNotIn(raw, query)
        self.assertIn("password_hash", query)
        self.assertEqual(params, (raw,))

    @patch("app.user_crud.fetch_all", return_value=[{"id": 1}, {"id": 3}])
    def test_active_admin_lock(self, fetch):
        self.assertEqual(users.lock_active_admin_ids(self.connection), {1, 3})
        self.assertIn("ORDER BY id FOR UPDATE", fetch.call_args.args[1])

    @patch("app.user_crud.execute_query", return_value=QueryResult(rowcount=1, lastrowid=2))
    def test_insert_and_safe_deactivation(self, execute):
        self.assertEqual(users.insert_user(self.connection, "cashier-test", "hash", "cashier"), 2)
        self.assertEqual(execute.call_args.args[2], ("cashier-test", "hash", "cashier", True))
        users.deactivate_user(self.connection, 2)
        self.assertIn("UPDATE users SET is_active = FALSE", execute.call_args.args[1])
        self.assertNotIn("DELETE", execute.call_args.args[1])

    @patch("app.user_crud.execute_query", return_value=QueryResult(rowcount=0, lastrowid=None))
    def test_update_whitelist(self, execute):
        users.update_user(self.connection, 2, {"role": "cashier", "password_hash": "new"})
        self.assertEqual(execute.call_args.args[2], ("cashier", "new", 2))
        for field in ("username", "id", "created_at", "x = 1; --"):
            with self.assertRaises(ValueError):
                users.update_user(self.connection, 2, {field: "bad"})
        execute.assert_called_once()

    @patch("app.user_crud.execute_query")
    @patch("app.user_crud.fetch_all")
    def test_transaction_guard(self, fetch, execute):
        self.connection.in_transaction = False
        for operation in (
            lambda: users.lock_active_admin_ids(self.connection),
            lambda: users.insert_user(self.connection, "a", "hash", "admin"),
            lambda: users.update_user(self.connection, 1, {"role": "cashier"}),
            lambda: users.deactivate_user(self.connection, 1),
        ):
            with self.assertRaises(RuntimeError):
                operation()
        fetch.assert_not_called()
        execute.assert_not_called()


if __name__ == "__main__":
    unittest.main()
