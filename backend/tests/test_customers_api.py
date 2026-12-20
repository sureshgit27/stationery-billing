"""Customer API and SQL tests. No database connections are opened."""
import unittest
from datetime import datetime
from unittest.mock import MagicMock, patch

from fastapi.testclient import TestClient
from mysql.connector import Error

from app import customer_crud as customers
from app.customer_schemas import CustomerCreate, CustomerListResponse, CustomerQueryParams
from app.database import QueryResult, get_db_connection
from app.main import app
from app.dependencies import get_current_user
from app.auth_schemas import UserResponse

URL = "/api/customers"
ITEM = URL + "/1"
BODY = {"name": "Example Stationery Buyer", "phone": "+91 90000 00000",
        "gstin": "33ABCDE1234F1Z5", "address": "Chennai", "state_code": "33"}
ROW = {**BODY, "id": 1, "is_active": True, "created_at": datetime(2026, 12, 18, 12)}


class TestCustomersAPI(unittest.TestCase):
    def setUp(self):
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
        self.enterContext(patch("app.main.initialize_pool"))
        overrides = app.dependency_overrides.copy()
        self.addCleanup(self.restore_overrides, overrides)
        app.dependency_overrides[get_db_connection] = lambda: self.connection
        self.enterContext(patch("app.main.validate_auth_configuration"))
        app.dependency_overrides[get_current_user] = lambda: UserResponse(
            id=1, username="test-admin", role="admin", is_active=True, created_at=None
        )
        self.client = self.enterContext(TestClient(app))
        self.listing = self.enterContext(patch("app.customer_crud.list_customers"))
        self.lock = self.enterContext(patch("app.customer_crud.lock_customer", return_value=ROW))
        self.read = self.enterContext(patch("app.customer_crud.read_customer", return_value=ROW))
        self.insert = self.enterContext(patch("app.customer_crud.insert_customer", return_value=1))
        self.update = self.enterContext(patch("app.customer_crud.update_customer"))
        self.deactivate = self.enterContext(patch("app.customer_crud.deactivate_customer"))

    def restore_overrides(self, overrides):
        app.dependency_overrides.clear()
        app.dependency_overrides.update(overrides)

    def check_rollback(self):
        self.connection.rollback.assert_called_once()
        self.connection.commit.assert_not_called()
        self.assertFalse(self.connection.in_transaction)

    def check_commit(self):
        self.connection.commit.assert_called_once()
        self.connection.rollback.assert_not_called()
        self.assertFalse(self.connection.in_transaction)

    def test_default_list(self):
        self.listing.return_value = CustomerListResponse(
            total=1, page=1, page_size=20, total_pages=1,
            has_next=False, has_previous=False, customers=[ROW],
        )
        response = self.client.get(URL)
        self.assertEqual(response.status_code, 200, response.text)
        self.assertEqual(response.json()["customers"][0]["name"], BODY["name"])
        self.listing.assert_called_once_with(self.connection, CustomerQueryParams())
        self.connection.start_transaction.assert_called_once_with(isolation_level="REPEATABLE READ", readonly=True)
        self.check_rollback()

    def test_list_custom_filters(self):
        params = CustomerQueryParams(page=2, page_size=1, search="33", is_active=False)
        self.listing.return_value = CustomerListResponse(
            total=2, page=2, page_size=1, total_pages=2,
            has_next=False, has_previous=True, customers=[{**ROW, "is_active": False}],
        )
        response = self.client.get(URL, params={
            "page": 2, "page_size": 1, "search": " 33 ", "is_active": "false"
        })
        self.assertEqual(response.status_code, 200, response.text)
        self.listing.assert_called_once_with(self.connection, params)
        self.check_rollback()

    def test_bad_query_rejected(self):
        for params in ({"page": 0}, {"page_size": 101}, {"search": "   "},
                       {"search": "x" * 151}, {"is_active": "bad"}, {"extra": "bad"}):
            self.assertEqual(self.client.get(URL, params=params).status_code, 422)
        self.listing.assert_not_called()
        self.connection.start_transaction.assert_not_called()

    def test_list_database_failure_rolls_back(self):
        self.listing.side_effect = Error(msg="private SQL", errno=1205)
        response = self.client.get(URL)
        self.assertEqual(response.status_code, 503)
        self.assertNotIn("private SQL", response.text)
        self.check_rollback()

    def test_detail_inactive_and_nullable_fields(self):
        self.read.return_value = {**ROW, "is_active": False, "phone": None, "created_at": None}
        response = self.client.get(ITEM)
        self.assertEqual(response.status_code, 200)
        self.assertFalse(response.json()["is_active"])
        self.assertIsNone(response.json()["phone"])
        self.assertIsNone(response.json()["created_at"])
        self.read.assert_called_once_with(self.connection, 1)

    def test_detail_missing(self):
        self.read.return_value = None
        self.assertEqual(self.client.get(ITEM).status_code, 404)

    def test_invalid_id_rejected(self):
        for value in ("0", "-1", "abc", "18446744073709551616"):
            self.assertEqual(self.client.get(URL + "/" + value).status_code, 422)
        self.read.assert_not_called()

    def test_create_normalizes_gstin_and_commits(self):
        response = self.client.post(URL, json={**BODY, "name": " Buyer ", "gstin": "33abcde1234f1z5"})
        self.assertEqual(response.status_code, 201, response.text)
        conn, model = self.insert.call_args.args
        self.assertIs(conn, self.connection)
        self.assertEqual(model.gstin, BODY["gstin"])
        self.assertEqual(model.name, "Buyer")
        self.check_commit()

    def test_create_minimal_name_only(self):
        self.read.return_value = {**ROW, "name": "Walk-in contact", "phone": None,
                                  "gstin": None, "address": None, "state_code": None}
        response = self.client.post(URL, json={"name": "Walk-in contact"})
        self.assertEqual(response.status_code, 201)
        model = self.insert.call_args.args[1]
        self.assertIsNone(model.gstin)
        self.assertTrue(model.is_active)
        self.check_commit()

    def test_create_validation(self):
        for overrides in (
            {"name": " "}, {"name": "x" * 151}, {"phone": "letters"},
            {"phone": "+"}, {"phone": "1" * 21}, {"gstin": "short"},
            {"gstin": "ABABCDE1234F1Z5"}, {"state_code": "3"}, {"state_code": "TN"},
            {"state_code": "29"}, {"address": "x" * 2001},
            {"created_at": "2026-01-01"}, {"id": 3},
        ):
            with self.subTest(overrides=overrides):
                self.assertEqual(self.client.post(URL, json={**BODY, **overrides}).status_code, 422)
        self.insert.assert_not_called()
        self.connection.start_transaction.assert_not_called()

    def test_create_rollback_on_invalid_result(self):
        self.read.return_value = {**ROW, "id": 0}
        self.assertEqual(self.client.post(URL, json=BODY).status_code, 500)
        self.insert.assert_called_once()
        self.check_rollback()

    def test_partial_update_clears_nullable_fields(self):
        self.read.return_value = {**ROW, "phone": None, "address": None}
        response = self.client.put(ITEM, json={"phone": None, "address": None})
        self.assertEqual(response.status_code, 200)
        self.lock.assert_called_once_with(self.connection, 1)
        self.update.assert_called_once_with(self.connection, 1, {"phone": None, "address": None})
        self.check_commit()

    def test_update_customer_profile(self):
        self.read.return_value = {**ROW, "name": "Updated buyer"}
        self.assertEqual(self.client.put(ITEM, json={"name": "Updated buyer"}).status_code, 200)
        self.update.assert_called_once_with(self.connection, 1, {"name": "Updated buyer"})
        self.check_commit()

    def test_update_checks_existing_state_when_gstin_changes(self):
        response = self.client.put(ITEM, json={"gstin": "29ABCDE1234F1Z5"})
        self.assertEqual(response.status_code, 422, response.text)
        self.update.assert_not_called()
        self.check_rollback()

    def test_update_checks_existing_gstin_when_state_changes(self):
        response = self.client.put(ITEM, json={"state_code": "29"})
        self.assertEqual(response.status_code, 422)
        self.update.assert_not_called()
        self.check_rollback()

    def test_update_gstin_and_state_together(self):
        self.read.return_value = {**ROW, "gstin": "29ABCDE1234F1Z5", "state_code": "29"}
        response = self.client.put(ITEM, json={"gstin": "29abcde1234f1z5", "state_code": "29"})
        self.assertEqual(response.status_code, 200)
        self.update.assert_called_once_with(self.connection, 1, {
            "gstin": "29ABCDE1234F1Z5", "state_code": "29",
        })
        self.check_commit()

    def test_gstin_can_be_cleared(self):
        self.read.return_value = {**ROW, "gstin": None}
        self.assertEqual(self.client.put(ITEM, json={"gstin": None}).status_code, 200)
        self.update.assert_called_once_with(self.connection, 1, {"gstin": None})
        self.check_commit()

    def test_legacy_profile_may_be_read_without_new_input_validation(self):
        self.read.return_value = {**ROW, "gstin": "", "phone": "", "name": " Legacy profile "}
        response = self.client.get(ITEM)
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["name"], " Legacy profile ")
        self.assertEqual(response.json()["gstin"], "")

    def test_update_missing_customer(self):
        self.lock.return_value = None
        self.assertEqual(self.client.put(ITEM, json={"name": "New"}).status_code, 404)
        self.update.assert_not_called()
        self.check_rollback()

    def test_update_rejects_invalid_input(self):
        for body in ({}, {"name": None}, {"is_active": None}, {"phone": "abc"},
                     {"id": 5}, {"created_at": "2026-01-01"}):
            self.assertEqual(self.client.put(ITEM, json=body).status_code, 422)
        self.update.assert_not_called()
        self.connection.start_transaction.assert_not_called()

    def test_reactivate_customer(self):
        self.lock.return_value = {**ROW, "is_active": False}
        self.assertEqual(self.client.put(ITEM, json={"is_active": True}).status_code, 200)
        self.update.assert_called_once_with(self.connection, 1, {"is_active": True})
        self.check_commit()

    def test_delete_soft_deactivates(self):
        response = self.client.delete(ITEM)
        self.assertEqual(response.status_code, 204)
        self.assertEqual(response.content, b"")
        self.deactivate.assert_called_once_with(self.connection, 1)
        self.check_commit()

    def test_delete_inactive_idempotent(self):
        self.lock.return_value = {**ROW, "is_active": False}
        self.assertEqual(self.client.delete(ITEM).status_code, 204)
        self.deactivate.assert_not_called()
        self.check_commit()

    def test_delete_missing(self):
        self.lock.return_value = None
        self.assertEqual(self.client.delete(ITEM).status_code, 404)
        self.deactivate.assert_not_called()
        self.check_rollback()

    def test_delete_failure_rolls_back(self):
        self.deactivate.side_effect = RuntimeError("private SQL error")
        response = self.client.delete(ITEM)
        self.assertEqual(response.status_code, 500)
        self.assertNotIn("private SQL error", response.text)
        self.check_rollback()

    def test_update_database_failure_rolls_back(self):
        self.update.side_effect = Error(msg="internal DB detail", errno=1213)
        response = self.client.put(ITEM, json={"name": "Updated"})
        self.assertEqual(response.status_code, 503)
        self.assertNotIn("internal DB detail", response.text)
        self.check_rollback()

    def test_openapi_retains_existing_and_registers_new_paths(self):
        paths = self.client.get("/openapi.json").json()["paths"]
        self.assertIn("/api/products", paths)
        self.assertIn("/api/product-units/lookup", paths)
        self.assertTrue({"get", "post"} <= set(paths[URL]))
        self.assertTrue({"get", "put", "delete"} <= set(paths[URL + "/{customer_id}"]))


class TestCustomerSQL(unittest.TestCase):
    def setUp(self):
        self.connection = MagicMock()
        self.connection.in_transaction = True

    def test_default_filters(self):
        self.assertEqual(customers.build_customer_filters(CustomerQueryParams()), (" WHERE is_active = %s", (True,)))

    def test_search_literal_escaping(self):
        raw = "O'Reilly_%!"
        where, values = customers.build_customer_filters(CustomerQueryParams(search=raw, is_active=False))
        self.assertNotIn(raw, where)
        for field in ("name", "phone", "gstin"):
            self.assertIn(f"{field} LIKE %s ESCAPE '!'", where)
        self.assertEqual(values, (False,) + ("%O'Reilly!_!%!!%",) * 3)

    @patch("app.customer_crud.fetch_one", return_value={"total": 11})
    @patch("app.customer_crud.fetch_all", return_value=[ROW])
    def test_count_and_page_same_filter(self, rows, count):
        params = CustomerQueryParams(page=2, page_size=10, search="Buyer")
        result = customers.list_customers(self.connection, params)
        where, values = customers.build_customer_filters(params)
        self.assertIn(where, count.call_args.args[1])
        self.assertIn(where, rows.call_args.args[1])
        self.assertEqual(count.call_args.args[2], values)
        self.assertEqual(rows.call_args.args[2], values + (10, 10))
        self.assertTrue(result.has_previous)
        self.assertFalse(result.has_next)
        self.assertEqual(result.total_pages, 2)

    @patch("app.customer_crud.fetch_one", return_value={"total": 0})
    @patch("app.customer_crud.fetch_all", return_value=[])
    def test_empty_page(self, *_):
        result = customers.list_customers(self.connection, CustomerQueryParams())
        self.assertEqual(result.total_pages, 0)
        self.assertEqual(result.customers, [])
        self.assertFalse(result.has_previous)
        self.assertFalse(result.has_next)

    @patch("app.customer_crud.fetch_one", return_value=ROW)
    def test_lock_query(self, fetch):
        self.assertEqual(customers.lock_customer(self.connection, 1), ROW)
        _, query, params = fetch.call_args.args
        self.assertIn("WHERE id = %s FOR UPDATE", query)
        self.assertEqual(params, (1,))

    @patch("app.customer_crud.execute_query", return_value=QueryResult(rowcount=1, lastrowid=4))
    def test_insert_uses_only_customer_table(self, execute):
        self.assertEqual(customers.insert_customer(self.connection, CustomerCreate(**BODY)), 4)
        _, sql, values = execute.call_args.args
        self.assertIn("INSERT INTO customers", sql)
        self.assertNotIn("invoices", sql)
        self.assertEqual(values, (*BODY.values(), True))

    @patch("app.customer_crud.execute_query", return_value=QueryResult(rowcount=0, lastrowid=None))
    def test_update_whitelist_preserves_invoice_snapshots(self, execute):
        customers.update_customer(self.connection, 1, {"name": "New", "phone": None})
        _, query, params = execute.call_args.args
        self.assertEqual(query, "UPDATE customers SET name = %s, phone = %s WHERE id = %s")
        self.assertEqual(params, ("New", None, 1))
        for field in ("id", "created_at", "invoice_id", "x = 1; --"):
            with self.assertRaises(ValueError):
                customers.update_customer(self.connection, 1, {field: 2})
        execute.assert_called_once()

    @patch("app.customer_crud.execute_query", return_value=QueryResult(rowcount=1, lastrowid=None))
    def test_deactivation_never_deletes_or_modifies_invoices(self, execute):
        customers.deactivate_customer(self.connection, 1)
        execute.assert_called_once_with(
            self.connection, "UPDATE customers SET is_active = FALSE WHERE id = %s AND is_active = TRUE", (1,)
        )

    @patch("app.customer_crud.execute_query")
    @patch("app.customer_crud.fetch_one")
    def test_no_write_without_transaction(self, fetch, execute):
        self.connection.in_transaction = False
        for action in (lambda: customers.lock_customer(self.connection, 1),
                       lambda: customers.insert_customer(self.connection, CustomerCreate(**BODY)),
                       lambda: customers.update_customer(self.connection, 1, {"name": "new"}),
                       lambda: customers.deactivate_customer(self.connection, 1)):
            with self.assertRaises(RuntimeError):
                action()
        fetch.assert_not_called()
        execute.assert_not_called()


if __name__ == "__main__":
    unittest.main()
