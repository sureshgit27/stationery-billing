"""Essential calculation, service, transaction and API tests; no MySQL connection."""
import os
import unittest
from decimal import Decimal as D
from unittest.mock import MagicMock, patch
from uuid import UUID

from fastapi.testclient import TestClient
from mysql.connector import Error
from pydantic import ValidationError

from app import billing_crud as db
from app.auth_schemas import UserResponse
from app.billing_schemas import CartRequest, CheckoutRequest, Discount, PaymentInput
from app.database import get_db_connection, QueryResult
from app.dependencies import get_current_user
from app.main import app
from app.services import billing_service as svc
from app.utils import calculations as c

A = UserResponse(id=1, username="test", role="cashier", is_active=True, created_at=None)
PID = 4
PRODUCT = dict(id=PID, is_active=1, name="Pen", sku="PEN", hsn_code="9608",
               unit="piece", tax_rate=D("18.00"), selling_price=D("118.00"),
               cost_price=D("50.00"), stock_qty=30)
UNIT = dict(id=9, product_id=PID, is_active=1, sku="BOX", unit_name="box",
            conversion_factor=10, selling_price=D("1000.00"))
CUSTOMER = dict(id=2, name="Test Customer", gstin=None, address=None, state_code="33", is_active=1)
CID = UUID("b2b5d190-e144-48b2-a2d7-d30da220d00b")


def cart(**changes):
    return CartRequest(**({"items": [{"product_id": PID, "quantity": 1}]} | changes))


class TestCalculations(unittest.TestCase):
    def test_exclusive(self):
        row = c.line_amounts(D("100"), D("10"), D("5"), D("18"), "exclusive", True)
        self.assertEqual(row["taxable_amount"], D("85"))
        self.assertEqual(row["tax_amount"], D("15.30"))
        self.assertEqual(row["cgst_amount"], D("7.65"))
        self.assertEqual(row["sgst_amount"], D("7.65"))
        self.assertEqual(row["total_price"], D("100.30"))

    def test_inclusive(self):
        row = c.line_amounts(D("118"), D("0"), D("0"), D("18"), "inclusive", True)
        self.assertEqual(row["subtotal"], D("100"))
        self.assertEqual(row["tax_amount"], D("18"))
        self.assertEqual(row["total_price"], D("118"))

    def test_inclusive_discount_decomposition(self):
        row = c.line_amounts(D("118"), D("11.80"), D("5.90"), D("18"), "inclusive", False)
        self.assertEqual(row["subtotal"], D("100"))
        self.assertEqual(row["item_discount"], D("10"))
        self.assertEqual(row["bill_discount_share"], D("5"))
        self.assertEqual(row["taxable_amount"], D("85"))
        self.assertEqual(row["igst_amount"], D("15.30"))
        self.assertEqual(row["total_price"], D("100.30"))

    def test_odd_paisa_tax_split(self):
        row = c.line_amounts(D("0.06"), D("0"), D("0"), D("18"), "exclusive", True)
        self.assertEqual(row["tax_amount"], D("0.01"))
        self.assertEqual(row["cgst_amount"]+row["sgst_amount"], row["tax_amount"])

    def test_full_discount_and_zero_tax(self):
        for mode in ("inclusive", "exclusive"):
            row = c.line_amounts(D("50"), D("20"), D("30"), D("0"), mode, True)
            self.assertEqual(row["total_price"], D("0"))
            self.assertEqual(row["bill_discount_share"], D("30"))

    def test_proportional_allocation(self):
        shares = c.allocate_discount(D("0.02"), [D("0.01")]*3)
        self.assertEqual(sum(shares), D("0.02"))
        self.assertTrue(all(D(0) <= s <= D("0.01") for s in shares))
        self.assertEqual(c.allocate_discount(D(0), [D(0)]), [D(0)])

    def test_discount_limits(self):
        with self.assertRaises(c.CalculationError):
            c.discount_amount(D("10"), Discount(value="11"))
        with self.assertRaises(ValidationError):
            Discount(kind="percent", value="101")

    def test_invoice_limit(self):
        with self.assertRaises(c.CalculationError):
            c.money("1000000000000")

    def test_cash_change(self):
        fields, rows = c.payment_totals(D("90"), [PaymentInput(payment_mode="cash", amount="90", amount_tendered="100")], False, None)
        self.assertEqual(fields["amount_paid"], D("90"))
        self.assertEqual(fields["change_returned"], D("10"))
        self.assertEqual(rows[0]["amount_tendered"], D("100"))
        self.assertEqual(fields["payment_status"], "paid")

    def test_split_payment(self):
        p = [PaymentInput(payment_mode="cash", amount="20"), PaymentInput(payment_mode="upi", amount="80")]
        self.assertEqual(c.payment_totals(D("100"), p, False, None)[0]["payment_mode"], "split")

    def test_credit_customer_required(self):
        with self.assertRaises(c.CalculationError):
            c.payment_totals(D("100"), [], True, None)
        fields, _ = c.payment_totals(D("100"), [], True, 2)
        self.assertEqual((fields["payment_mode"], fields["payment_status"]), ("credit", "unpaid"))
        fields, _ = c.payment_totals(D("100"), [PaymentInput(payment_mode="card", amount="20")], True, 2)
        self.assertEqual(fields["payment_status"], "partial")

    def test_payment_over_under_and_tender_rejected(self):
        for amount in ("99", "101"):
            with self.assertRaises(c.CalculationError):
                c.payment_totals(D("100"), [PaymentInput(payment_mode="cash", amount=amount)], False, 1)
        for args in ({"payment_mode": "cash", "amount": "20", "amount_tendered": "10"},
                     {"payment_mode": "upi", "amount": "20", "amount_tendered": "30"},
                     {"payment_mode": "card", "amount": "0"}):
            with self.assertRaises(ValidationError):
                PaymentInput(**args)

    def test_zero_payment_free_bill(self):
        fields, rows = c.payment_totals(D("0"), [], False, None)
        self.assertEqual(fields["payment_status"], "paid")
        self.assertEqual(rows, [])

    def test_input_rejects_duplicate_and_spoofed_price(self):
        for items in ([{"product_id": PID, "quantity": True}],
                      [{"product_id": PID, "quantity": 0}],
                      [{"product_id": PID, "quantity": 1, "unit_price": "0"}],
                      [{"product_id": PID, "quantity": 1}]*2):
            with self.assertRaises(ValidationError):
                cart(items=items)


class TestBillingService(unittest.TestCase):
    def setUp(self):
        self.enterContext(patch.dict(os.environ, {"STATIONERY_GST_PRICE_MODE": "inclusive", "STATIONERY_SHOP_STATE_CODE": "33"}))
        self.conn = MagicMock()
        self.conn.in_transaction = False
        self.conn.start_transaction.side_effect = lambda **kw: setattr(self.conn, "in_transaction", True)
        self.conn.rollback.side_effect = lambda: setattr(self.conn, "in_transaction", False)
        self.conn.commit.side_effect = lambda: setattr(self.conn, "in_transaction", False)
        self.product = self.enterContext(patch("app.crud.get_product_by_id", return_value=PRODUCT.copy()))
        self.lock_product = self.enterContext(patch("app.crud.lock_product_by_id", return_value=PRODUCT.copy()))
        self.unit = self.enterContext(patch("app.product_unit_crud.read_unit", return_value=UNIT.copy()))
        self.lock_unit = self.enterContext(patch("app.product_unit_crud.lock_unit", return_value=UNIT.copy()))
        self.customer = self.enterContext(patch("app.customer_crud.read_customer", return_value=CUSTOMER.copy()))
        self.lock_customer = self.enterContext(patch("app.customer_crud.lock_customer", return_value=CUSTOMER.copy()))
        self.account = self.enterContext(patch("app.user_crud.lock_user", return_value={"id": 1, "role": "cashier", "is_active": 1}))
        self.lookup = self.enterContext(patch("app.billing_crud.find_invoice_id", return_value=None))
        self.insert = self.enterContext(patch("app.billing_crud.insert_invoice", return_value=55))
        self.item = self.enterContext(patch("app.billing_crud.insert_item", return_value=56))
        self.payment = self.enterContext(patch("app.billing_crud.insert_payment", return_value=57))
        self.stock = self.enterContext(patch("app.billing_crud.deduct_stock"))
        self.movement = self.enterContext(patch("app.crud.create_stock_movement", return_value=58))
        self.detail = self.enterContext(patch("app.billing_crud.read_invoice"))

    def request(self, request_cart=None):
        request_cart = request_cart or cart()
        quote = svc.quote_cart(self.conn, request_cart)
        self.conn.reset_mock()
        self.detail.return_value = MagicMock(items=quote.items, payments=[1], grand_total=quote.grand_total, amount_paid=quote.grand_total)
        return CheckoutRequest(checkout_id=CID, cart=request_cart, quote_digest=quote.quote_digest,
                               payments=[PaymentInput(payment_mode="cash", amount=quote.grand_total)])

    def test_quote_read_only(self):
        q = svc.quote_cart(self.conn, cart())
        self.assertEqual(q.grand_total, D("118"))
        self.assertEqual(q.taxable_amount, D("100"))
        self.conn.start_transaction.assert_called_once_with(isolation_level="REPEATABLE READ", readonly=True)
        self.conn.rollback.assert_called_once()
        self.conn.commit.assert_not_called()
        self.insert.assert_not_called()
        self.assertNotIn("cost_price", q.items[0].model_dump())

    def test_quote_igst_and_rounding(self):
        q = svc.quote_cart(self.conn, cart(place_of_supply="29", items=[{"product_id": PID, "quantity": 1, "discount": {"value": "0.75"}}], round_to_rupee=True))
        self.assertEqual(q.igst_amount, q.tax_amount)
        self.assertEqual(q.cgst_amount, D(0))
        self.assertEqual(q.grand_total, D("117"))
        self.assertEqual(q.round_off, D("-0.25"))

    def test_stock_aggregation(self):
        with self.assertRaises(svc.BillingConflict):
            svc.quote_cart(self.conn, cart(items=[{"product_id": PID, "quantity": 21}, {"product_id": PID, "product_unit_id": 9, "quantity": 1}]))
        self.conn.rollback.assert_called_once()

    def test_wrong_unit_owner(self):
        self.unit.return_value["product_id"] = 999
        with self.assertRaises(svc.BillingNotFound):
            svc.quote_cart(self.conn, cart(items=[{"product_id": PID, "product_unit_id": 9, "quantity": 1}]))

    def test_inactive_product_and_unit(self):
        self.product.return_value["is_active"] = 0
        with self.assertRaises(svc.BillingConflict):
            svc.quote_cart(self.conn, cart())
        self.product.return_value["is_active"] = 1
        self.unit.return_value["is_active"] = 0
        with self.assertRaises(svc.BillingConflict):
            svc.quote_cart(self.conn, cart(items=[{"product_id": PID, "product_unit_id": 9, "quantity": 1}]))

    def test_customer_conflict(self):
        self.customer.return_value["gstin"] = "29XXXXXXXXXXXXX"
        with self.assertRaises(svc.BillingConflict):
            svc.quote_cart(self.conn, cart(customer_id=2))

    def test_config_fails_closed(self):
        with patch.dict(os.environ, {"STATIONERY_GST_PRICE_MODE": ""}):
            with self.assertRaises(svc.BillingConfigurationError):
                svc.quote_cart(self.conn, cart())

    def test_commit_uses_locked_prices_cost_and_stock(self):
        r = self.request(cart(items=[{"product_id": PID, "quantity": 2}, {"product_id": PID, "product_unit_id": 9, "quantity": 1}]))
        svc.checkout(self.conn, A, r)
        self.conn.commit.assert_called_once()
        self.conn.rollback.assert_not_called()
        self.assertEqual(self.item.call_count, 2)
        self.assertEqual(self.item.call_args.args[1]["cost_price"], D("50.00"))
        self.stock.assert_called_once_with(self.conn, PID, 30, 12)
        self.assertEqual(self.movement.call_args.kwargs["quantity_change"], -12)
        self.assertEqual(self.movement.call_args.kwargs["invoice_id"], 55)
        self.assertEqual(self.insert.call_args.args[1]["user_id"], A.id)

    def test_changed_price_rejected_before_write(self):
        r = self.request()
        self.lock_product.return_value["selling_price"] = D("120")
        with self.assertRaises(svc.BillingConflict):
            svc.checkout(self.conn, A, r)
        self.insert.assert_not_called()
        self.conn.commit.assert_not_called()
        self.conn.rollback.assert_called_once()

    def test_duplicate_checkout_rejected_before_stock(self):
        r = self.request()
        self.lookup.return_value = 55
        with self.assertRaises(svc.BillingConflict):
            svc.checkout(self.conn, A, r)
        self.insert.assert_not_called()
        self.stock.assert_not_called()
        self.conn.rollback.assert_called_once()

    def test_revoked_account(self):
        r = self.request()
        self.account.return_value["is_active"] = 0
        with self.assertRaises(svc.BillingForbidden):
            svc.checkout(self.conn, A, r)
        self.insert.assert_not_called()

    def test_rollback_on_movement_failure(self):
        r = self.request()
        self.movement.side_effect = Error("Injected", errno=1213)
        with self.assertRaises(Error):
            svc.checkout(self.conn, A, r)
        self.insert.assert_called_once()
        self.stock.assert_called_once()
        self.conn.rollback.assert_called_once()
        self.conn.commit.assert_not_called()

    def test_rollback_on_payment_failure(self):
        r = self.request()
        self.payment.side_effect = RuntimeError("Injected")
        with self.assertRaises(RuntimeError):
            svc.checkout(self.conn, A, r)
        self.stock.assert_not_called()
        self.conn.rollback.assert_called_once()
        self.conn.commit.assert_not_called()

    def test_read_detail_failure_rolls_back(self):
        r = self.request()
        self.detail.return_value = None
        with self.assertRaises(RuntimeError):
            svc.checkout(self.conn, A, r)
        self.conn.rollback.assert_called_once()

    def test_required_transaction(self):
        with self.assertRaises(RuntimeError):
            svc.create_in_transaction(self.conn, A, None)


class TestBillingSQL(unittest.TestCase):
    @patch("app.billing_crud.execute_query", return_value=QueryResult(1, 1))
    def test_parameterized_insert(self, execute):
        conn = MagicMock(in_transaction=True)
        row = {key: i for i, key in enumerate(db.ITEM_COLUMNS)}
        db.insert_item(conn, row)
        sql, params = execute.call_args.args[1:]
        self.assertEqual(sql.count("%s"), len(db.ITEM_COLUMNS))
        self.assertEqual(params, tuple(row[key] for key in db.ITEM_COLUMNS))

    @patch("app.billing_crud.execute_query", return_value=QueryResult(0, None))
    def test_stock_guard(self, execute):
        conn = MagicMock(in_transaction=True)
        with self.assertRaises(RuntimeError):
            db.deduct_stock(conn, 1, 10, 1)
        self.assertEqual(execute.call_args.args[2], (9, 1, 10))

    @patch("app.billing_crud.fetch_all", return_value=[])
    def test_search_literal_safe(self, fetch):
        db.search_catalog(None, "x%_'", 30)
        sql, params = fetch.call_args.args[1:]
        self.assertNotIn("x%_'", sql)
        self.assertIn("%x!%!_'%", params)
        self.assertIn("UNION ALL", sql)


class TestBillingAPI(unittest.TestCase):
    def setUp(self):
        self.conn = MagicMock(in_transaction=False)
        self.enterContext(patch("app.main.initialize_pool"))
        self.enterContext(patch("app.main.validate_auth_configuration"))
        self.enterContext(patch.dict(os.environ, {"STATIONERY_GST_PRICE_MODE": "inclusive", "STATIONERY_SHOP_STATE_CODE": "33"}))
        originals = app.dependency_overrides.copy()
        self.addCleanup(lambda: (app.dependency_overrides.clear(), app.dependency_overrides.update(originals)))
        app.dependency_overrides[get_db_connection] = lambda: self.conn
        self.client = self.enterContext(TestClient(app))

    def authorize(self):
        app.dependency_overrides[get_current_user] = lambda: A

    def test_billing_requires_authentication(self):
        for path in ("/config", "/catalog?query=x", "/invoices", "/invoices/1"):
            self.assertEqual(self.client.get("/api/billing" + path).status_code, 401)

    def test_configuration_cashier(self):
        self.authorize()
        self.assertEqual(self.client.get("/api/billing/config").json()["price_mode"], "inclusive")

    def test_invalid_cart_before_quote(self):
        self.authorize()
        with patch("app.services.billing_service.quote_cart") as quote:
            r = self.client.post("/api/billing/quote", json={"items": []})
            self.assertEqual(r.status_code, 422)
            quote.assert_not_called()

    def test_conflict_translation(self):
        self.authorize()
        with patch("app.services.billing_service.quote_cart", side_effect=svc.BillingConflict("Insufficient stock")):
            r = self.client.post("/api/billing/quote", json=cart().model_dump(mode="json"))
            self.assertEqual(r.status_code, 409)

    def test_invoice_not_found(self):
        self.authorize()
        with patch("app.services.billing_service.get_invoice_by_checkout", side_effect=svc.BillingNotFound("Missing")):
            self.assertEqual(self.client.get("/api/billing/invoices/by-checkout/" + str(CID)).status_code, 404)


if __name__ == "__main__":
    unittest.main()
