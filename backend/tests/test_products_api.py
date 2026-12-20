"""Product API contract tests. All database access is mocked."""
import unittest
from datetime import datetime
from unittest.mock import MagicMock, patch

from fastapi.testclient import TestClient
from mysql.connector import Error

from app import crud
from app.database import get_db_connection, QueryResult
from app.main import app
from app.dependencies import get_current_user
from app.auth_schemas import UserResponse
from app.schemas import ProductListResponse, ProductQueryParams, ProductResponse
from app.services import inventory_service

NOW = datetime(2026, 12, 18, 12)
BODY = {
    "sku": "TEST-PEN", "barcode": "TEST-BC", "name": "Blue Pen",
    "brand": "Pilot", "category_id": 2, "cost_price": "6.00",
    "selling_price": "10.00", "tax_rate": "18.00", "stock_qty": 25,
}
ROW = {
    **BODY, "id": 21, "category_name": "Pens", "created_at": NOW,
    "updated_at": NOW, "is_low_stock": False,
}
URL = "/api/products"


class TestProductsAPI(unittest.TestCase):
    def setUp(self):
        self.connection = MagicMock()
        self.connection.in_transaction = False

        # Patch startup and override the dependency before any request.
        # Tests never open the MySQL pool or use a database connection.
        startup = patch("app.main.initialize_pool")
        self.startup = startup.start()
        self.addCleanup(startup.stop)
        originals = app.dependency_overrides.copy()
        self.addCleanup(self.restore_overrides, originals)
        app.dependency_overrides[get_db_connection] = lambda: self.connection
        self.enterContext(patch("app.main.validate_auth_configuration"))
        app.dependency_overrides[get_current_user] = lambda: UserResponse(
            id=1, username="test-admin", role="admin", is_active=True, created_at=None
        )
        self.client = self.enterContext(TestClient(app))

    def restore_overrides(self, originals):
        app.dependency_overrides.clear()
        app.dependency_overrides.update(originals)

    @patch("app.crud.get_paginated_products")
    def test_list_default_and_filters(self, get_page):
        get_page.return_value = ProductListResponse(
            total=1, page=1, page_size=20, total_pages=1,
            has_next=False, has_previous=False, products=[ROW],
        )
        response = self.client.get(URL)
        self.assertEqual(response.status_code, 200, response.text)
        self.assertEqual(response.json()["products"][0]["id"], 21)
        self.assertEqual(get_page.call_args.args[1], ProductQueryParams())
        self.connection.start_transaction.assert_called_once_with(
            isolation_level="REPEATABLE READ", readonly=True
        )
        self.connection.rollback.assert_called_once()
        self.connection.commit.assert_not_called()

        response = self.client.get(URL, params={
            "page": 2, "page_size": 5, "category_id": 2,
            "is_active": "false", "search": "  Blue Pen  ",
        })
        self.assertEqual(response.status_code, 200, response.text)
        params = get_page.call_args.args[1]
        self.assertEqual(params.model_dump(), {
            "page": 2, "page_size": 5, "category_id": 2,
            "is_active": False, "search": "Blue Pen",
        })

    @patch("app.crud.get_paginated_products")
    def test_invalid_queries_rejected_before_read(self, get_page):
        for params in (
            {"page": 0}, {"page_size": 101}, {"category_id": 0},
            {"is_active": "invalid"}, {"search": "   "},
            {"search": "x" * 201}, {"unexpected": "x"},
        ):
            with self.subTest(params=params):
                self.assertEqual(self.client.get(URL, params=params).status_code, 422)
        get_page.assert_not_called()
        self.connection.start_transaction.assert_not_called()

    @patch("app.crud.get_paginated_products", side_effect=Error(msg="timeout", errno=1205))
    def test_list_error_rolls_back_and_returns_503(self, _):
        response = self.client.get(URL)
        self.assertEqual(response.status_code, 503)
        self.connection.rollback.assert_called_once()
        self.connection.commit.assert_not_called()

    @patch("app.crud.get_product_by_id")
    def test_detail_includes_inactive_product(self, read):
        read.return_value = {**ROW, "is_active": False}
        response = self.client.get(f"{URL}/21")
        self.assertEqual(response.status_code, 200)
        self.assertFalse(response.json()["is_active"])
        read.assert_called_once_with(self.connection, 21)

    @patch("app.crud.get_product_by_id", return_value=None)
    def test_detail_missing(self, _):
        self.assertEqual(self.client.get(f"{URL}/999").status_code, 404)

    @patch("app.crud.get_product_by_id")
    def test_detail_invalid_id(self, read):
        for invalid in ("0", "-1", "abc", "18446744073709551616"):
            self.assertEqual(self.client.get(f"{URL}/{invalid}").status_code, 422)
        read.assert_not_called()

    @patch("app.services.inventory_service.create_product")
    def test_create_delegates_opening_stock(self, create):
        create.return_value = ProductResponse.model_validate(ROW)
        response = self.client.post(URL, json=BODY)
        self.assertEqual(response.status_code, 201, response.text)
        self.assertEqual(response.json()["stock_qty"], 25)
        self.assertEqual(create.call_args.args[1].stock_qty, 25)
        self.assertIs(create.call_args.args[0], self.connection)
        self.connection.start_transaction.assert_not_called()

    @patch("app.services.inventory_service.create_product")
    def test_invalid_create_does_not_call_service(self, create):
        for override in (
            {"stock_qty": -1}, {"stock_qty": 1.5}, {"selling_price": "-1"},
            {"category_id": 0}, {"sku": "   "}, {"extra": "forbidden"},
        ):
            with self.subTest(override=override):
                self.assertEqual(self.client.post(URL, json={**BODY, **override}).status_code, 422)
        create.assert_not_called()

    @patch("app.services.inventory_service.update_product")
    def test_update_preserves_explicit_null_and_false(self, update):
        update.return_value = ProductResponse.model_validate({
            **ROW, "barcode": None, "is_active": False,
        })
        response = self.client.put(f"{URL}/21", json={"barcode": None, "is_active": False})
        self.assertEqual(response.status_code, 200, response.text)
        connection, product_id, model = update.call_args.args
        self.assertIs(connection, self.connection)
        self.assertEqual(product_id, 21)
        self.assertEqual(model.model_dump(exclude_unset=True), {
            "barcode": None, "is_active": False,
        })
        self.connection.start_transaction.assert_not_called()

    @patch("app.services.inventory_service.update_product")
    def test_direct_stock_update_and_invalid_body_rejected(self, update):
        for data in ({"stock_qty": 0}, {}, {"name": None}, {"tax_rate": 101}):
            self.assertEqual(self.client.put(f"{URL}/21", json=data).status_code, 422)
        update.assert_not_called()

    @patch("app.services.inventory_service.soft_delete_product_record",
           return_value=QueryResult(rowcount=1, lastrowid=None))
    @patch("app.services.inventory_service.lock_product_by_id")
    def test_delete_calls_real_soft_delete_service(self, lock, deactivate):
        lock.return_value = {**ROW, "is_active": True}
        response = self.client.delete(f"{URL}/21")
        self.assertEqual(response.status_code, 204, response.text)
        self.assertEqual(response.content, b"")
        lock.assert_called_once_with(self.connection, 21)
        deactivate.assert_called_once_with(self.connection, 21)
        self.connection.start_transaction.assert_called_once()
        self.connection.commit.assert_called_once()

    @patch("app.services.inventory_service.soft_delete_product_record")
    @patch("app.services.inventory_service.lock_product_by_id", return_value={"is_active": False})
    def test_delete_inactive_is_idempotent(self, _, deactivate):
        response = self.client.delete(f"{URL}/21")
        self.assertEqual(response.status_code, 204)
        deactivate.assert_not_called()

    @patch("app.services.inventory_service.lock_product_by_id", return_value=None)
    def test_delete_missing_rolls_back(self, _):
        self.assertEqual(self.client.delete(f"{URL}/21").status_code, 404)
        self.connection.rollback.assert_called_once()
        self.connection.commit.assert_not_called()

    @patch("app.services.inventory_service.soft_delete_product_record",
           return_value=QueryResult(rowcount=0, lastrowid=None))
    @patch("app.services.inventory_service.lock_product_by_id", return_value={"is_active": True})
    def test_delete_failed_update_rolls_back(self, *_):
        response = self.client.delete(f"{URL}/21")
        self.assertEqual(response.status_code, 500)
        self.assertEqual(response.json()["detail"], "An unexpected inventory error occurred")
        self.connection.rollback.assert_called_once()
        self.connection.commit.assert_not_called()

    @patch("app.services.inventory_service.create_product")
    def test_create_business_errors(self, create):
        for exc, code in (
            (inventory_service.CategoryNotFoundError("Missing category"), 404),
            (inventory_service.DuplicateSKUError("Duplicate SKU"), 409),
            (inventory_service.DuplicateBarcodeError("Duplicate barcode"), 409),
            (inventory_service.DuplicateProductError("Duplicate product"), 409),
        ):
            create.side_effect = exc
            self.assertEqual(self.client.post(URL, json=BODY).status_code, code)

    @patch("app.services.inventory_service.update_product")
    def test_update_business_errors(self, update):
        for exc, code in (
            (inventory_service.ProductNotFoundError("Missing product"), 404),
            (inventory_service.CategoryNotFoundError("Missing category"), 404),
            (inventory_service.BaseUnitChangeError("Cannot change base unit"), 409),
            (inventory_service.DuplicateProductError("Duplicate product"), 409),
        ):
            update.side_effect = exc
            self.assertEqual(self.client.put(f"{URL}/21", json={"unit": "box"}).status_code, code)

    @patch("app.crud.get_product_by_id")
    def test_database_error_details_are_not_exposed(self, read):
        for errno, status in ((2003, 503), (1062, 409), (1452, 409), (9999, 500)):
            read.side_effect = Error(msg="private SQL detail", errno=errno)
            response = self.client.get(f"{URL}/21")
            self.assertEqual(response.status_code, status)
            self.assertNotIn("private SQL detail", response.text)

    def test_router_is_registered_in_openapi(self):
        schema = self.client.get("/openapi.json").json()["paths"]
        self.assertTrue({"get", "post"} <= set(schema[URL]))
        self.assertTrue({"get", "put", "delete"} <= set(schema[f"{URL}/{{product_id}}"]))


class TestProductSearchSQL(unittest.TestCase):
    def test_no_search_keeps_original_filter(self):
        clause, values = crud.build_product_filters(ProductQueryParams())
        self.assertEqual(clause, " WHERE p.is_active = %s")
        self.assertEqual(values, (True,))

    def test_search_escapes_wildcards_and_parameterizes_all_fields(self):
        raw = "O'Reilly_%!"
        clause, values = crud.build_product_filters(ProductQueryParams(
            category_id=2, is_active=False, search=raw,
        ))
        self.assertNotIn(raw, clause)
        self.assertIn("p.category_id = %s", clause)
        for name in ("name", "sku", "barcode", "brand"):
            self.assertIn(f"p.{name} LIKE %s ESCAPE '!'", clause)
        self.assertEqual(values, (False, 2) + ("%O'Reilly!_!%!!%",) * 4)

    @patch("app.crud.fetch_all", return_value=[ROW])
    @patch("app.crud.fetch_one", return_value={"total": 11})
    def test_search_count_and_page_share_filters(self, count, rows):
        connection = MagicMock()
        params = ProductQueryParams(page=2, page_size=10, search="pen")
        result = crud.get_paginated_products(connection, params)
        filters, values = crud.build_product_filters(params)
        self.assertIn(filters, count.call_args.args[1])
        self.assertIn(filters, rows.call_args.args[1])
        self.assertEqual(count.call_args.args[2], values)
        self.assertEqual(rows.call_args.args[2], values + (10, 10))
        self.assertEqual(result.total_pages, 2)
        self.assertTrue(result.has_previous)
        self.assertFalse(result.has_next)


if __name__ == "__main__":
    unittest.main()
