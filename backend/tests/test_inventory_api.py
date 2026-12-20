"""Focused inventory tests; all database access is mocked."""
import unittest
from decimal import Decimal
from unittest.mock import MagicMock, patch

from fastapi.testclient import TestClient
from pydantic import ValidationError

from app.auth_schemas import UserResponse
from app.database import QueryResult, get_db_connection
from app.dependencies import get_current_user
from app.inventory_schemas import StockChange, StockQuery, MovementQuery, ReconciliationQuery, Movement
from app import inventory_crud as db
from app.services import stock_service as svc
from app.main import app

ADMIN = UserResponse(id=1, username="admin", role="admin", is_active=True, created_at=None)
CASHIER = UserResponse(id=2, username="cashier", role="cashier", is_active=True, created_at=None)
PRODUCT = {"id": 4, "stock_qty": 10, "is_active": 1}
UNIT = {"id": 9, "product_id": 4, "conversion_factor": 10, "is_active": 1}
LEDGER = [{"id": 8, "stock_before": 0, "stock_after": 10, "quantity_change": 10}]


def request(**updates):
    return StockChange(**({"product_id": 4, "movement_type": "purchase", "quantity_change": 2,
                           "expected_stock": 10, "expected_last_movement_id": 8, "remarks": "Delivery received"} | updates))


def movement(**updates):
    return Movement(**({"id": 99, "product_id": 4, "user_id": 1, "invoice_id": None, "return_id": None,
                        "movement_type": "purchase", "quantity_change": 2, "stock_before": 10,
                        "stock_after": 12, "remarks": "Delivery received", "created_at": None} | updates))


class TestStockInput(unittest.TestCase):
    def test_valid_purchase(self):
        self.assertEqual(request().quantity_change, 2)

    def test_signed_adjustments(self):
        self.assertEqual(request(movement_type="adjustment", quantity_change=-2).quantity_change, -2)

    def test_reject_invalid_changes(self):
        for changes in ({"quantity_change": 0}, {"quantity_change": True}, {"quantity_change": -1},
                        {"quantity_change": 2147483648}, {"expected_stock": -1}, {"expected_stock": True},
                        {"movement_type": "sale"}, {"movement_type": "return"}, {"movement_type": "opening"},
                        {"movement_type": "adjustment", "product_unit_id": 9}, {"remarks": " "},
                        {"remarks": "x"*256}, {"stock_after": 500}, {"user_id": 9}):
            with self.subTest(changes=changes), self.assertRaises(ValidationError):
                request(**changes)

    def test_date_window(self):
        with self.assertRaises(ValidationError):
            MovementQuery(date_from="2026-12-20", date_to="2026-12-20")
        self.assertEqual(MovementQuery(date_from="2026-12-19", date_to="2026-12-20").date_to.day, 20)

    def test_ledger_rejects_changed_or_missing_records(self):
        for stock, rows in ((10, []), (11, LEDGER),
                            (10, [{"stock_before": 5, "stock_after": 10, "quantity_change": 5}]),
                            (10, [{"stock_before": 0, "stock_after": 10, "quantity_change": 9}])):
            with self.subTest(stock=stock, rows=rows), self.assertRaises(svc.StockConflict):
                svc.verify_ledger(stock, rows)
        svc.verify_ledger(10, LEDGER)
        svc.verify_ledger(0, [])


class TestStockService(unittest.TestCase):
    def setUp(self):
        self.conn = MagicMock(in_transaction=False)
        self.conn.start_transaction.side_effect = lambda **kw: setattr(self.conn, "in_transaction", True)
        self.conn.rollback.side_effect = lambda: setattr(self.conn, "in_transaction", False)
        self.conn.commit.side_effect = lambda: setattr(self.conn, "in_transaction", False)
        self.user = self.enterContext(patch("app.user_crud.lock_user", return_value={"id": 1, "role": "admin", "is_active": 1}))
        self.product = self.enterContext(patch("app.crud.lock_product_by_id", return_value=PRODUCT.copy()))
        self.unit = self.enterContext(patch("app.product_unit_crud.lock_unit", return_value=UNIT.copy()))
        self.ledger = self.enterContext(patch("app.inventory_crud.lock_ledger", return_value=LEDGER.copy()))
        self.update = self.enterContext(patch("app.inventory_crud.update_stock"))
        self.insert = self.enterContext(patch("app.crud.create_stock_movement", return_value=99))
        self.read = self.enterContext(patch("app.inventory_crud.read_movement", return_value=movement()))

    def test_purchase_atomic_success(self):
        self.assertEqual(svc.change_stock(self.conn, ADMIN, request()).stock_after, 12)
        self.update.assert_called_once_with(self.conn, 4, 10, 12)
        self.ledger.assert_called_once_with(self.conn, 4)
        self.assertEqual(self.insert.call_args.kwargs["user_id"], 1)
        self.assertEqual(self.insert.call_args.kwargs["movement_type"], "purchase")
        self.conn.commit.assert_called_once()
        self.conn.rollback.assert_not_called()

    def test_bulk_purchase_uses_conversion(self):
        self.read.return_value = movement(quantity_change=20, stock_after=30)
        svc.change_stock(self.conn, ADMIN, request(product_unit_id=9))
        self.update.assert_called_once_with(self.conn, 4, 10, 30)
        self.unit.assert_called_once_with(self.conn, 4, 9)

    def test_negative_adjustment(self):
        self.read.return_value = movement(movement_type="adjustment", quantity_change=-3, stock_after=7)
        svc.change_stock(self.conn, ADMIN, request(movement_type="adjustment", quantity_change=-3))
        self.update.assert_called_once_with(self.conn, 4, 10, 7)

    def test_zero_stock_first_purchase(self):
        self.product.return_value["stock_qty"] = 0
        self.ledger.return_value = []
        self.read.return_value = movement(stock_before=0, stock_after=2)
        svc.change_stock(self.conn, ADMIN, request(expected_stock=0, expected_last_movement_id=None))
        self.update.assert_called_once_with(self.conn, 4, 0, 2)

    def assert_no_writes(self):
        self.update.assert_not_called()
        self.insert.assert_not_called()
        self.conn.commit.assert_not_called()
        self.conn.rollback.assert_called_once()

    def test_stale_expected_stock_rejected(self):
        with self.assertRaises(svc.StockConflict):
            svc.change_stock(self.conn, ADMIN, request(expected_stock=9))
        self.assert_no_writes()

    def test_stale_ledger_version_rejected_even_same_stock(self):
        with self.assertRaises(svc.StockConflict):
            svc.change_stock(self.conn, ADMIN, request(expected_last_movement_id=7))
        self.assert_no_writes()

    def test_negative_stock_rejected(self):
        with self.assertRaises(svc.StockConflict):
            svc.change_stock(self.conn, ADMIN, request(movement_type="adjustment", quantity_change=-11))
        self.assert_no_writes()

    def test_overflow_stock_rejected(self):
        with self.assertRaises(svc.StockConflict):
            svc.change_stock(self.conn, ADMIN, request(quantity_change=2147483647))
        self.assert_no_writes()

    def test_missing_product_rejected(self):
        self.product.return_value = None
        with self.assertRaises(svc.StockNotFound):
            svc.change_stock(self.conn, ADMIN, request())
        self.assert_no_writes()

    def test_inactive_product_rejected(self):
        self.product.return_value["is_active"] = 0
        with self.assertRaises(svc.StockConflict):
            svc.change_stock(self.conn, ADMIN, request())
        self.assert_no_writes()

    def test_inactive_unit_rejected(self):
        self.unit.return_value["is_active"] = 0
        with self.assertRaises(svc.StockConflict):
            svc.change_stock(self.conn, ADMIN, request(product_unit_id=9))
        self.assert_no_writes()

    def test_wrong_owner_unit_rejected(self):
        self.unit.return_value["product_id"] = 5
        with self.assertRaises(svc.StockNotFound):
            svc.change_stock(self.conn, ADMIN, request(product_unit_id=9))
        self.assert_no_writes()

    def test_account_revoked_rejected(self):
        self.user.return_value["is_active"] = 0
        with self.assertRaises(svc.StockForbidden):
            svc.change_stock(self.conn, ADMIN, request())
        self.assert_no_writes()

    def test_ledger_mismatch_rejected(self):
        self.ledger.return_value = []
        with self.assertRaises(svc.StockConflict):
            svc.change_stock(self.conn, ADMIN, request())
        self.assert_no_writes()

    def test_ledger_insert_failure_rollback(self):
        self.insert.side_effect = RuntimeError("Injected write failure")
        with self.assertRaises(RuntimeError):
            svc.change_stock(self.conn, ADMIN, request())
        self.update.assert_called_once()
        self.conn.rollback.assert_called_once()
        self.conn.commit.assert_not_called()

    def test_saved_movement_mismatch_rollback(self):
        self.read.return_value = movement(stock_after=13)
        with self.assertRaises(RuntimeError):
            svc.change_stock(self.conn, ADMIN, request())
        self.conn.rollback.assert_called_once()
        self.conn.commit.assert_not_called()

    def test_without_transaction_rejected(self):
        with self.assertRaises(RuntimeError):
            svc.change_in_transaction(self.conn, ADMIN, request())
        self.update.assert_not_called()

    def test_read_snapshot_rollback(self):
        with svc.read_snapshot(self.conn):
            self.assertTrue(self.conn.in_transaction)
        self.conn.start_transaction.assert_called_once_with(isolation_level="REPEATABLE READ", readonly=True)
        self.conn.rollback.assert_called_once()


class TestInventorySQL(unittest.TestCase):
    @patch("app.inventory_crud.execute_query", return_value=QueryResult(1, None))
    def test_stock_update_parameterization(self, execute):
        db.update_stock(MagicMock(in_transaction=True), 4, 10, 12)
        self.assertEqual(execute.call_args.args[2], (12, 4, 10))
        self.assertIn("AND stock_qty = %s", execute.call_args.args[1])

    @patch("app.inventory_crud.execute_query", return_value=QueryResult(0, None))
    def test_stock_guard_zero_rows(self, execute):
        with self.assertRaises(RuntimeError):
            db.update_stock(MagicMock(in_transaction=True), 4, 10, 12)

    @patch("app.inventory_crud.fetch_one", return_value={"total": 0})
    @patch("app.inventory_crud.fetch_all", return_value=[])
    def test_stock_filter_parameterized(self, fetch, count):
        result = db.list_stock(None, StockQuery(search="A%_", low_stock=True))
        self.assertEqual(result.total, 0)
        self.assertIn("%A!%!_%", fetch.call_args.args[2])
        self.assertNotIn("A%_", fetch.call_args.args[1])

    @patch("app.inventory_crud.fetch_one", return_value={"total": 0})
    @patch("app.inventory_crud.fetch_all", return_value=[])
    def test_reconciliation_pagination(self, fetch, count):
        out = db.reconcile(None, ReconciliationQuery(product_id=4, mismatches_only=True))
        self.assertEqual(out.mismatched_products, 0)
        self.assertIn("LAG(stock_after", fetch.call_args.args[1])
        self.assertEqual(fetch.call_args.args[2], (4, 20, 0))


class TestInventoryAPI(unittest.TestCase):
    def setUp(self):
        self.conn = MagicMock(in_transaction=False)
        self.enterContext(patch("app.main.initialize_pool"))
        self.enterContext(patch("app.main.validate_auth_configuration"))
        old = app.dependency_overrides.copy()
        self.addCleanup(lambda: (app.dependency_overrides.clear(), app.dependency_overrides.update(old)))
        app.dependency_overrides[get_db_connection] = lambda: self.conn
        self.client = self.enterContext(TestClient(app))

    def authorize(self, user=ADMIN):
        app.dependency_overrides[get_current_user] = lambda: user

    def test_missing_token(self):
        self.assertEqual(self.client.get("/api/inventory/summary").status_code, 401)

    def test_cashier_forbidden(self):
        self.authorize(CASHIER)
        self.assertEqual(self.client.get("/api/inventory/summary").status_code, 403)
        self.assertEqual(self.client.post("/api/inventory/movements", json=request().model_dump(mode="json")).status_code, 403)

    def test_admin_change_response(self):
        self.authorize()
        with patch("app.services.stock_service.change_stock", return_value=movement()) as change:
            response = self.client.post("/api/inventory/movements", json=request().model_dump(mode="json"))
            self.assertEqual(response.status_code, 201, response.text)
            self.assertEqual(response.json()["stock_after"], 12)
            self.assertEqual(change.call_args.args[1], ADMIN)

    def test_conflict_status(self):
        self.authorize()
        with patch("app.services.stock_service.change_stock", side_effect=svc.StockConflict("Stale")):
            self.assertEqual(self.client.post("/api/inventory/movements", json=request().model_dump(mode="json")).status_code, 409)

    def test_invalid_request(self):
        self.authorize()
        with patch("app.services.stock_service.change_stock") as change:
            response = self.client.post("/api/inventory/movements", json={"movement_type": "sale"})
            self.assertEqual(response.status_code, 422)
            change.assert_not_called()

    def test_summary_response(self):
        self.authorize()
        values = dict(total_products=10, active_products=10, inactive_products=0,
                      active_low_stock_products=2, active_out_of_stock_products=0,
                      total_stock=678, active_stock=678,
                      inventory_valuation=Decimal("15710.00"), active_inventory_valuation=Decimal("15710.00"))
        with patch("app.inventory_crud.summary", return_value=values):
            response = self.client.get("/api/inventory/summary")
            self.assertEqual(response.status_code, 200, response.text)
            self.assertEqual(response.json()["total_stock"], 678)
        self.conn.rollback.assert_called_once()


if __name__ == "__main__":
    unittest.main()
