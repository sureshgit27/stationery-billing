"""Bulk unit API, service transaction, schema and SQL tests (mocked DB)."""
import unittest
from decimal import Decimal
from unittest.mock import MagicMock, patch

from fastapi.testclient import TestClient
from mysql.connector import Error

from app import product_unit_crud as units
from app.database import get_db_connection, QueryResult
from app.main import app
from app.dependencies import get_current_user
from app.auth_schemas import UserResponse
from app.product_unit_schemas import ProductUnitCreate, ProductUnitResponse

BODY = {
    "sku": "TEST-BOX", "barcode": "TEST-BOX-BC", "unit_name": "box",
    "conversion_factor": 10, "selling_price": "90.00",
}
ROW = {
    **BODY, "id": 11, "product_id": 1, "product_name": "Pen",
    "base_unit": "piece", "base_stock_qty": 27,
    "is_active": True, "product_is_active": True,
}
URL = "/api/products/1/units"
ITEM = URL + "/11"
LOOKUP = "/api/product-units/lookup"


class TestProductUnitsAPI(unittest.TestCase):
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
        self.connection.rollback.side_effect = end
        self.connection.commit.side_effect = end

        self.enterContext(patch("app.main.initialize_pool"))
        previous = app.dependency_overrides.copy()
        self.addCleanup(self.restore_overrides, previous)
        app.dependency_overrides[get_db_connection] = lambda: self.connection
        self.enterContext(patch("app.main.validate_auth_configuration"))
        app.dependency_overrides[get_current_user] = lambda: UserResponse(
            id=1, username="test-admin", role="admin", is_active=True, created_at=None
        )
        self.client = self.enterContext(TestClient(app))

        self.parent = self.enterContext(patch(
            "app.services.product_unit_service.lock_product_by_id",
            return_value={"id": 1, "is_active": True},
        ))
        self.lock = self.enterContext(patch(
            "app.product_unit_crud.lock_unit", return_value=dict(ROW)
        ))
        self.read = self.enterContext(patch(
            "app.product_unit_crud.read_unit", return_value=dict(ROW)
        ))
        self.insert = self.enterContext(patch(
            "app.product_unit_crud.insert_unit", return_value=11
        ))
        self.write = self.enterContext(patch("app.product_unit_crud.update_unit"))
        self.deactivate = self.enterContext(patch("app.product_unit_crud.deactivate_unit"))
        self.history = self.enterContext(patch(
            "app.product_unit_crud.unit_has_history", return_value=False
        ))

    def restore_overrides(self, previous):
        app.dependency_overrides.clear()
        app.dependency_overrides.update(previous)

    def assert_rolled_back(self):
        self.connection.commit.assert_not_called()
        self.connection.rollback.assert_called_once()
        self.assertFalse(self.connection.in_transaction)

    def assert_committed(self):
        self.connection.commit.assert_called_once()
        self.connection.rollback.assert_not_called()
        self.assertFalse(self.connection.in_transaction)

    @patch("app.crud.get_product_by_id", return_value={"id": 1})
    @patch("app.product_unit_crud.list_units")
    def test_list_includes_derived_availability(self, listing, _):
        listing.return_value = [ROW, {**ROW, "id": 12, "is_active": False}]
        response = self.client.get(URL)
        self.assertEqual(response.status_code, 200, response.text)
        self.assertEqual([row["available_quantity"] for row in response.json()], [2, 0])
        listing.assert_called_once_with(self.connection, 1, None)
        self.connection.start_transaction.assert_called_once_with(
            isolation_level="REPEATABLE READ", readonly=True
        )
        self.assert_rolled_back()

    @patch("app.crud.get_product_by_id", return_value={"id": 1})
    @patch("app.product_unit_crud.list_units", return_value=[])
    def test_list_filters_and_empty_response(self, listing, _):
        response = self.client.get(URL, params={"is_active": "false"})
        self.assertEqual(response.json(), [])
        listing.assert_called_once_with(self.connection, 1, False)
        self.assert_rolled_back()

    @patch("app.crud.get_product_by_id", return_value=None)
    @patch("app.product_unit_crud.list_units")
    def test_list_missing_parent_is_404(self, listing, _):
        self.assertEqual(self.client.get(URL).status_code, 404)
        listing.assert_not_called()
        self.assert_rolled_back()

    def test_detail_scoped_to_parent(self):
        response = self.client.get(ITEM)
        self.assertEqual(response.status_code, 200)
        self.read.assert_called_once_with(self.connection, 1, 11)
        self.read.return_value = None
        self.assertEqual(self.client.get("/api/products/2/units/11").status_code, 404)

    def test_create_uses_atomic_service(self):
        response = self.client.post(URL, json=BODY)
        self.assertEqual(response.status_code, 201, response.text)
        self.assertEqual(response.json()["available_quantity"], 2)
        self.parent.assert_called_once_with(self.connection, 1)
        conn, parent, unit = self.insert.call_args.args
        self.assertIs(conn, self.connection)
        self.assertEqual(parent, 1)
        self.assertEqual(unit.conversion_factor, 10)
        self.assertEqual(unit.selling_price, Decimal("90.00"))
        self.assert_committed()

    def test_create_missing_parent_rolls_back(self):
        self.parent.return_value = None
        self.assertEqual(self.client.post(URL, json=BODY).status_code, 404)
        self.insert.assert_not_called()
        self.assert_rolled_back()

    def test_create_inactive_parent_rolls_back(self):
        self.parent.return_value = {"id": 1, "is_active": False}
        self.assertEqual(self.client.post(URL, json=BODY).status_code, 409)
        self.insert.assert_not_called()
        self.assert_rolled_back()

    def test_duplicate_unit_rolls_back(self):
        self.insert.side_effect = Error(msg="duplicate details", errno=1062)
        response = self.client.post(URL, json=BODY)
        self.assertEqual(response.status_code, 409)
        self.assertNotIn("duplicate details", response.text)
        self.assert_rolled_back()

    def test_invalid_created_response_rolls_back(self):
        self.read.return_value = {**ROW, "conversion_factor": 0}
        self.assertEqual(self.client.post(URL, json=BODY).status_code, 500)
        self.insert.assert_called_once()
        self.assert_rolled_back()

    def test_create_validation(self):
        for change in (
            {"conversion_factor": 0}, {"conversion_factor": -1},
            {"conversion_factor": 1.5}, {"conversion_factor": True},
            {"conversion_factor": 2147483648}, {"selling_price": "-0.01"},
            {"selling_price": "1.234"}, {"sku": "  "}, {"unit_name": ""},
            {"barcode": " "}, {"product_id": 1}, {"stock_qty": 27},
        ):
            with self.subTest(change=change):
                self.assertEqual(self.client.post(URL, json={**BODY, **change}).status_code, 422)
        self.insert.assert_not_called()
        self.connection.start_transaction.assert_not_called()

    def test_price_update_can_clear_barcode_and_preserve_zero(self):
        self.read.return_value = {**ROW, "selling_price": "0.00", "barcode": None}
        response = self.client.put(ITEM, json={"selling_price": "0.00", "barcode": None})
        self.assertEqual(response.status_code, 200, response.text)
        self.write.assert_called_once_with(
            self.connection, 1, 11, {"selling_price": Decimal("0.00"), "barcode": None}
        )
        self.history.assert_not_called()
        self.assert_committed()

    def test_parent_locked_before_unit(self):
        order = []
        self.parent.side_effect = lambda *_: order.append("product") or {"id": 1, "is_active": True}
        self.lock.side_effect = lambda *_: order.append("unit") or ROW
        self.assertEqual(self.client.put(ITEM, json={"selling_price": "99.00"}).status_code, 200)
        self.assertEqual(order, ["product", "unit"])

    def test_conversion_change_without_history(self):
        self.read.return_value = {**ROW, "conversion_factor": 5}
        response = self.client.put(ITEM, json={"conversion_factor": 5})
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["available_quantity"], 5)
        self.history.assert_called_once_with(self.connection, 11)
        self.write.assert_called_once_with(self.connection, 1, 11, {"conversion_factor": 5})
        self.assert_committed()

    def test_historical_conversion_cannot_change(self):
        self.history.return_value = True
        self.assertEqual(self.client.put(ITEM, json={"conversion_factor": 12}).status_code, 409)
        self.write.assert_not_called()
        self.assert_rolled_back()

    def test_historical_name_cannot_change(self):
        self.history.return_value = True
        self.assertEqual(self.client.put(ITEM, json={"unit_name": "pack"}).status_code, 409)
        self.write.assert_not_called()
        self.assert_rolled_back()

    def test_unchanged_historical_meaning_is_allowed(self):
        self.history.return_value = True
        self.assertEqual(self.client.put(ITEM, json={"conversion_factor": 10, "unit_name": "box"}).status_code, 200)
        self.history.assert_not_called()
        self.assert_committed()

    def test_update_missing_or_wrong_parent_unit(self):
        self.lock.return_value = None
        self.assertEqual(self.client.put(ITEM, json={"selling_price": "10.00"}).status_code, 404)
        self.write.assert_not_called()
        self.assert_rolled_back()

    def test_cannot_activate_unit_of_inactive_product(self):
        self.parent.return_value = {"id": 1, "is_active": False}
        self.assertEqual(self.client.put(ITEM, json={"is_active": True}).status_code, 409)
        self.write.assert_not_called()
        self.assert_rolled_back()

    def test_can_reactivate_unit_of_active_product(self):
        self.lock.return_value = {**ROW, "is_active": False}
        self.assertEqual(self.client.put(ITEM, json={"is_active": True}).status_code, 200)
        self.write.assert_called_once_with(self.connection, 1, 11, {"is_active": True})
        self.assert_committed()

    def test_update_validation_rejects_protected_fields(self):
        for data in ({}, {"conversion_factor": None}, {"product_id": 2},
                     {"base_stock_qty": 0}, {"available_quantity": 1},
                     {"selling_price": None}, {"is_active": None}):
            with self.subTest(data=data):
                self.assertEqual(self.client.put(ITEM, json=data).status_code, 422)
        self.write.assert_not_called()
        self.connection.start_transaction.assert_not_called()

    def test_delete_deactivates_even_with_history(self):
        self.history.return_value = True
        response = self.client.delete(ITEM)
        self.assertEqual(response.status_code, 204)
        self.assertEqual(response.content, b"")
        self.deactivate.assert_called_once_with(self.connection, 1, 11)
        self.history.assert_not_called()
        self.assert_committed()

    def test_delete_inactive_is_idempotent(self):
        self.lock.return_value = {**ROW, "is_active": False}
        self.assertEqual(self.client.delete(ITEM).status_code, 204)
        self.deactivate.assert_not_called()
        self.assert_committed()

    def test_delete_failure_rolls_back(self):
        self.deactivate.side_effect = RuntimeError("Unexpected row count")
        self.assertEqual(self.client.delete(ITEM).status_code, 500)
        self.assert_rolled_back()

    def test_delete_missing_unit_rolls_back(self):
        self.lock.return_value = None
        self.assertEqual(self.client.delete(ITEM).status_code, 404)
        self.deactivate.assert_not_called()
        self.assert_rolled_back()

    @patch("app.product_unit_crud.lookup_active_unit", return_value=ROW)
    def test_lookup_sku_and_barcode(self, lookup):
        self.assertEqual(self.client.get(LOOKUP, params={"sku": "TEST-BOX"}).status_code, 200)
        lookup.assert_called_once_with(self.connection, sku="TEST-BOX", barcode=None)
        lookup.reset_mock()
        self.assertEqual(self.client.get(LOOKUP, params={"barcode": "TEST-BOX-BC"}).status_code, 200)
        lookup.assert_called_once_with(self.connection, sku=None, barcode="TEST-BOX-BC")

    @patch("app.product_unit_crud.lookup_active_unit", return_value=None)
    def test_lookup_missing_or_inactive(self, _):
        self.assertEqual(self.client.get(LOOKUP, params={"sku": "MISSING"}).status_code, 404)

    @patch("app.product_unit_crud.lookup_active_unit")
    def test_lookup_requires_exactly_one_identifier(self, lookup):
        for params in ({}, {"sku": "X", "barcode": "Y"}, {"sku": "  "}, {"barcode": "x" * 101}):
            self.assertEqual(self.client.get(LOOKUP, params=params).status_code, 422)
        lookup.assert_not_called()

    def test_invalid_path_id_rejected(self):
        for path in ("/api/products/0/units", "/api/products/1/units/0",
                     "/api/products/1/units/18446744073709551616"):
            self.assertEqual(self.client.get(path).status_code, 422)
        self.read.assert_not_called()

    def test_database_timeout_rolls_back_and_returns_503(self):
        self.write.side_effect = Error(msg="private SQL", errno=1205)
        response = self.client.put(ITEM, json={"selling_price": "10.00"})
        self.assertEqual(response.status_code, 503)
        self.assertNotIn("private SQL", response.text)
        self.assert_rolled_back()

    def test_existing_and_new_routes_registered(self):
        paths = self.client.get("/openapi.json").json()["paths"]
        self.assertIn("/api/products", paths)
        self.assertTrue({"get", "post"} <= set(paths["/api/products/{product_id}/units"]))
        self.assertTrue({"get", "put", "delete"} <= set(paths["/api/products/{product_id}/units/{unit_id}"]))
        self.assertIn("get", paths[LOOKUP])


class TestProductUnitSQL(unittest.TestCase):
    def setUp(self):
        self.connection = MagicMock()
        self.connection.in_transaction = True

    @patch("app.product_unit_crud.fetch_one", return_value=ROW)
    def test_lookup_sql_is_scoped_and_parameterized(self, fetch):
        raw = "x' OR 1=1 --"
        units.lookup_active_unit(self.connection, barcode=raw)
        _, query, values = fetch.call_args.args
        self.assertIn("pu.barcode = %s", query)
        self.assertIn("pu.is_active = TRUE", query)
        self.assertIn("p.is_active = TRUE", query)
        self.assertNotIn(raw, query)
        self.assertEqual(values, (raw,))

    @patch("app.product_unit_crud.fetch_all", return_value=[])
    def test_list_sql_active_false_is_bound(self, fetch):
        units.list_units(self.connection, 1, False)
        _, query, params = fetch.call_args.args
        self.assertIn("pu.product_id = %s AND pu.is_active = %s", query)
        self.assertEqual(params, (1, False))

    @patch("app.product_unit_crud.fetch_one", return_value={"id": 99})
    def test_history_and_unit_use_locking_read(self, fetch):
        self.assertTrue(units.unit_has_history(self.connection, 11))
        _, sql, values = fetch.call_args.args
        self.assertIn("invoice_items WHERE product_unit_id = %s LIMIT 1 FOR UPDATE", sql)
        self.assertEqual(values, (11,))
        units.lock_unit(self.connection, 1, 11)
        _, sql, values = fetch.call_args.args
        self.assertIn("product_id = %s AND id = %s FOR UPDATE", sql)
        self.assertEqual(values, (1, 11))

    @patch("app.product_unit_crud.execute_query", return_value=QueryResult(rowcount=1, lastrowid=11))
    def test_insert_writes_only_product_units(self, execute):
        self.assertEqual(units.insert_unit(self.connection, 1, ProductUnitCreate(**BODY)), 11)
        _, query, params = execute.call_args.args
        self.assertIn("INSERT INTO product_units", query)
        self.assertEqual(params, (1, "TEST-BOX", "TEST-BOX-BC", "box", 10, Decimal("90.00"), True))

    @patch("app.product_unit_crud.execute_query", return_value=QueryResult(rowcount=0, lastrowid=None))
    def test_update_whitelist_and_unchanged_rowcount(self, execute):
        units.update_unit(self.connection, 1, 11, {"barcode": None, "is_active": False})
        _, query, params = execute.call_args.args
        self.assertEqual(query, "UPDATE product_units SET barcode = %s, is_active = %s WHERE product_id = %s AND id = %s")
        self.assertEqual(params, (None, False, 1, 11))
        for field in ("product_id", "id", "stock_qty", "x = 1; --"):
            with self.assertRaises(ValueError):
                units.update_unit(self.connection, 1, 11, {field: 0})
        execute.assert_called_once()

    @patch("app.product_unit_crud.execute_query", return_value=QueryResult(rowcount=1, lastrowid=None))
    def test_deactivation_is_update_not_delete(self, execute):
        units.deactivate_unit(self.connection, 1, 11)
        _, query, params = execute.call_args.args
        self.assertIn("UPDATE product_units SET is_active = FALSE", query)
        self.assertNotIn("DELETE", query)
        self.assertEqual(params, (1, 11))

    @patch("app.product_unit_crud.execute_query")
    @patch("app.product_unit_crud.fetch_one")
    def test_inactive_transaction_guard(self, fetch, execute):
        self.connection.in_transaction = False
        for operation in (
            lambda: units.lock_unit(self.connection, 1, 11),
            lambda: units.unit_has_history(self.connection, 11),
            lambda: units.insert_unit(self.connection, 1, ProductUnitCreate(**BODY)),
            lambda: units.update_unit(self.connection, 1, 11, {"is_active": False}),
            lambda: units.deactivate_unit(self.connection, 1, 11),
        ):
            with self.assertRaises(RuntimeError):
                operation()
        execute.assert_not_called()
        fetch.assert_not_called()

    def test_availability_is_not_a_reservation_and_respects_active_states(self):
        for overrides, expected in (
            ({}, 2), ({"base_stock_qty": 9}, 0),
            ({"product_is_active": False}, 0), ({"is_active": False}, 0),
        ):
            result = ProductUnitResponse.model_validate({**ROW, **overrides})
            self.assertEqual(result.available_quantity, expected)


if __name__ == "__main__":
    unittest.main()
