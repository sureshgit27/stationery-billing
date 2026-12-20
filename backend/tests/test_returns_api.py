"""Historical refund allocation, transaction and API tests; no live database."""
from copy import deepcopy
from decimal import Decimal as D
import unittest
from unittest.mock import MagicMock, patch
from uuid import UUID

from fastapi.testclient import TestClient
from pydantic import ValidationError

from app.auth_schemas import UserResponse
from app.database import get_db_connection, QueryResult
from app.dependencies import get_current_user
from app.main import app
from app.return_schemas import ReturnCart, CreateReturn, ReturnDetail, ReturnQuery
from app import return_crud as db
from app.services import return_service as svc

ADMIN = UserResponse(id=1, username="admin", role="admin", is_active=True, created_at=None)
CASHIER = UserResponse(id=2, username="cashier", role="cashier", is_active=True, created_at=None)
REQUEST = UUID("e5cc8c4d-94d5-4546-9cea-5ce34d588693")
INVOICE = dict(id=1, invoice_number="POS-TEST", status="completed", payment_status="paid",
               amount_paid=D("32.00"), grand_total=D("32.00"), round_off=D("-0.25"),
               taxable_amount=D("27.33"), tax_amount=D("4.92"))
LINES = [
    dict(id=11, product_id=4, product_unit_id=None, product_name="Pen", unit_name="piece",
         quantity=3, conversion_factor=1, base_quantity=3, taxable_amount=D("10.00"), tax_amount=D("1.80"), total_price=D("11.80")),
    dict(id=12, product_id=4, product_unit_id=8, product_name="Pen", unit_name="box",
         quantity=2, conversion_factor=10, base_quantity=20, taxable_amount=D("17.33"), tax_amount=D("3.12"), total_price=D("20.45")),
]
PAYMENTS = [{"amount": D("32.00")}]


def cart(items=None, **changes):
    return ReturnCart(**({"invoice_id": 1, "items": items if items is not None else [
        {"invoice_item_id": 12, "quantity": 1, "restock_quantity": 9}]} | changes))


def records():
    return deepcopy((INVOICE, LINES, PAYMENTS, [], []))


def history_from_quote(quote, rid=1):
    header = dict(id=rid, return_type=quote.return_type, refund_amount=quote.refund_amount)
    lines = [dict(item.model_dump(include={"invoice_item_id","quantity","base_quantity","restock_quantity","taxable_amount","tax_amount","refund_amount"}),
                  id=idx+1, return_id=rid) for idx, item in enumerate(quote.items)]
    return header, lines


class TestReturnCalculations(unittest.TestCase):
    def setUp(self):
        self.conn = MagicMock()
        self.data = records()
        self.load = self.enterContext(patch("app.return_crud.load_invoice", side_effect=lambda *a: self.data))

    def quote(self, c=None):
        return svc._prepare(self.conn, c or cart(), False)

    def test_proportional_paisa_exact(self):
        total = D("10.01")
        portions = [svc.prorate(total, q, 3)-svc.prorate(total, q-1, 3) for q in range(1, 4)]
        self.assertEqual(sum(portions), total)
        self.assertTrue(all(p >= 0 for p in portions))

    def test_negative_roundoff_cap(self):
        caps = svc._line_caps(INVOICE, LINES)
        self.assertEqual(sum(caps.values()), D("32.00"))
        self.assertEqual(caps[11], D("11.71"))
        self.assertEqual(caps[12], D("20.29"))

    def test_positive_roundoff_cap(self):
        caps = svc._line_caps(dict(INVOICE, grand_total=D("32.75"), round_off=D("0.50")), LINES)
        self.assertEqual(sum(caps.values()), D("32.75"))

    def test_partial_bulk_and_damaged_stock(self):
        q = self.quote()
        self.assertEqual(q.return_type, "partial")
        self.assertEqual(q.resulting_invoice_status, "partially_returned")
        self.assertEqual(q.items[0].base_quantity, 10)
        self.assertEqual(q.items[0].restock_quantity, 9)
        self.assertEqual(q.refund_amount, D("10.15"))

    def test_multiple_returns_reconcile_exactly(self):
        first = self.quote()
        header, history = history_from_quote(first)
        self.data[0]["status"] = "partially_returned"
        self.data[3].append(header)
        self.data[4].extend(history)
        second = self.quote(cart(items=[{"invoice_item_id":12,"quantity":1,"restock_quantity":10},
                                       {"invoice_item_id":11,"quantity":3,"restock_quantity":3}]))
        self.assertEqual(second.return_type, "full")
        self.assertEqual(second.resulting_invoice_status, "returned")
        self.assertEqual(first.refund_amount+second.refund_amount, D("32.00"))
        self.assertEqual(first.items[0].taxable_amount+second.items[1].taxable_amount, D("17.33"))

    def test_prior_return_limit(self):
        q = self.quote()
        h, lines = history_from_quote(q)
        self.data[0]["status"] = "partially_returned"
        self.data[3].append(h)
        self.data[4].extend(lines)
        with self.assertRaises(svc.ReturnConflict):
            self.quote(cart(items=[{"invoice_item_id":12,"quantity":2,"restock_quantity":20}]))

    def test_cancellation_restocks_all(self):
        q = self.quote(cart(items=[],operation="cancellation"))
        self.assertEqual(q.return_type, "cancellation")
        self.assertEqual(q.refund_amount, D("32.00"))
        self.assertEqual(sum(i.restock_quantity for i in q.items), 23)
        self.assertEqual(q.resulting_invoice_status, "cancelled")

    def test_full_return_can_record_damaged(self):
        q = self.quote(cart(items=[{"invoice_item_id":11,"quantity":3,"restock_quantity":0},
                                  {"invoice_item_id":12,"quantity":2,"restock_quantity":0}]))
        self.assertEqual(q.return_type, "full")
        self.assertEqual(q.refund_amount, D("32.00"))
        self.assertEqual(sum(i.restock_quantity for i in q.items), 0)

    def test_cancel_after_partial_rejected(self):
        q = self.quote()
        h, lines = history_from_quote(q)
        self.data[0]["status"] = "partially_returned"
        self.data[3].append(h)
        self.data[4].extend(lines)
        with self.assertRaises(svc.ReturnConflict):
            self.quote(cart(items=[],operation="cancellation"))

    def test_unpaid_or_partial_rejected(self):
        for status in ("partial", "unpaid"):
            self.data[0]["payment_status"] = status
            with self.assertRaises(svc.ReturnConflict):
                self.quote()

    def test_payment_mismatch_rejected(self):
        self.data[2][0]["amount"]=D("1")
        with self.assertRaises(svc.ReturnConflict):
            self.quote()

    def test_excess_restock_rejected(self):
        with self.assertRaises(svc.ReturnConflict):
            self.quote(cart(items=[{"invoice_item_id":12,"quantity":1,"restock_quantity":11}]))

    def test_wrong_invoice_item_rejected(self):
        with self.assertRaises(svc.ReturnNotFound):
            self.quote(cart(items=[{"invoice_item_id":999,"quantity":1,"restock_quantity":1}]))

    def test_corrupt_historical_invoice_rejected(self):
        self.data[1][0]["tax_amount"]=D("99")
        with self.assertRaises(svc.ReturnConflict):
            self.quote()

    def test_corrupt_prior_refund_rejected(self):
        q = self.quote()
        h, lines = history_from_quote(q)
        self.data[0]["status"] = "partially_returned"
        lines[0]["refund_amount"] += D("0.01")
        self.data[3].append(h)
        self.data[4].extend(lines)
        with self.assertRaises(svc.ReturnConflict):
            self.quote()

    def test_already_cancelled_rejected(self):
        q = self.quote(cart(items=[],operation="cancellation"))
        h, lines = history_from_quote(q)
        self.data[0]["status"] = "cancelled"
        self.data[3].append(h)
        self.data[4].extend(lines)
        with self.assertRaises(svc.ReturnConflict):
            self.quote()

    def test_cross_invoice_history_fails_closed(self):
        self.load.side_effect = db.ReturnHistoryError("Cross-invoice history")
        with self.assertRaises(svc.ReturnConflict):
            self.quote()

    def test_no_invoice(self):
        self.data = None
        with self.assertRaises(svc.ReturnNotFound):
            self.quote()

    def test_zero_total_refund(self):
        self.data[0].update(grand_total=D(0), amount_paid=D(0), round_off=D(0), taxable_amount=D(0), tax_amount=D(0))
        self.data[2].clear()
        for l in self.data[1]:
            l.update(taxable_amount=D(0), tax_amount=D(0), total_price=D(0))
        self.assertEqual(self.quote().refund_amount, D(0))

    def test_return_cart_invalid_shapes(self):
        for data in ({"invoice_id":1,"items":[]},
                     {"invoice_id":1,"items":[{"invoice_item_id":11,"quantity":True,"restock_quantity":1}]},
                     {"invoice_id":1,"operation":"cancellation","items":[{"invoice_item_id":11,"quantity":1,"restock_quantity":1}]},
                     {"invoice_id":1,"items":[{"invoice_item_id":11,"quantity":1,"restock_quantity":0}]*2},
                     {"invoice_id":1,"items":[{"invoice_item_id":11,"quantity":1,"restock_quantity":1,"refund_amount":"100"}]}):
            with self.assertRaises(ValidationError):
                ReturnCart(**data)


class TestReturnService(unittest.TestCase):
    def setUp(self):
        self.conn = MagicMock(in_transaction=False)
        self.conn.start_transaction.side_effect = lambda **kw: setattr(self.conn, "in_transaction", True)
        self.conn.rollback.side_effect = lambda: setattr(self.conn, "in_transaction", False)
        self.conn.commit.side_effect = lambda: setattr(self.conn, "in_transaction", False)
        self.data = records()
        self.load = self.enterContext(patch("app.return_crud.load_invoice", side_effect=lambda *a: self.data))
        self.account = self.enterContext(patch("app.user_crud.lock_user", return_value={"id":1,"is_active":1,"role":"admin"}))
        self.find = self.enterContext(patch("app.return_crud.find_return_id", return_value=None))
        self.product = self.enterContext(patch("app.crud.lock_product_by_id", return_value={"id":4,"stock_qty":20,"is_active":0}))
        self.ledger = self.enterContext(patch("app.inventory_crud.lock_ledger", return_value=[{"id":1,"quantity_change":20,"stock_before":0,"stock_after":20}]))
        self.header = self.enterContext(patch("app.return_crud.insert_return",return_value=33))
        self.line = self.enterContext(patch("app.return_crud.insert_item",return_value=34))
        self.stock = self.enterContext(patch("app.return_crud.restore_stock"))
        self.movement = self.enterContext(patch("app.crud.create_stock_movement",return_value=35))
        self.status = self.enterContext(patch("app.return_crud.update_invoice_status"))
        self.read = self.enterContext(patch("app.return_crud.read_return"))

    def request(self, c=None):
        c = c or cart()
        q = svc.quote_return(self.conn, c)
        self.conn.reset_mock()
        self.read.return_value = ReturnDetail(id=33,return_number=svc.return_number(REQUEST),invoice_id=1,
             user_id=1,return_type=q.return_type,reason="Test",refund_amount=q.refund_amount,created_at=None,
             items=[dict(l.model_dump(include={"invoice_item_id","quantity","base_quantity","restock_quantity","taxable_amount","tax_amount","refund_amount"}),id=i+34,return_id=33)
                    for i,l in enumerate(q.items)])
        return CreateReturn(request_id=REQUEST,cart=c,quote_digest=q.quote_digest,reason="Test")

    def test_quote_read_only(self):
        svc.quote_return(self.conn,cart())
        self.conn.start_transaction.assert_called_once_with(isolation_level="REPEATABLE READ",readonly=True)
        self.conn.rollback.assert_called_once()
        self.header.assert_not_called()

    def test_partial_commit_and_inactive_restock(self):
        r=self.request()
        saved=svc.create_return(self.conn,ADMIN,r)
        self.assertEqual(saved.return_type,"partial")
        self.stock.assert_called_once_with(self.conn,4,20,29)
        self.status.assert_called_once_with(self.conn,1,"completed","partially_returned")
        self.assertEqual(self.movement.call_args.kwargs["return_id"],33)
        self.assertEqual(self.movement.call_args.kwargs["invoice_id"],1)
        self.conn.commit.assert_called_once()

    def test_cancellation_aggregates_product(self):
        r=self.request(cart(items=[],operation="cancellation"))
        svc.create_return(self.conn,ADMIN,r)
        self.stock.assert_called_once_with(self.conn,4,20,43)
        self.assertEqual(self.movement.call_args.kwargs["movement_type"],"cancellation")
        self.status.assert_called_once_with(self.conn,1,"completed","cancelled")

    def test_no_restock_damaged(self):
        r=self.request(cart(items=[{"invoice_item_id":12,"quantity":1,"restock_quantity":0}]))
        svc.create_return(self.conn,ADMIN,r)
        self.stock.assert_not_called()
        self.movement.assert_not_called()
        self.conn.commit.assert_called_once()

    def test_duplicate_rejected(self):
        r=self.request()
        self.find.return_value=33
        with self.assertRaises(svc.ReturnConflict):
            svc.create_return(self.conn,ADMIN,r)
        self.header.assert_not_called()
        self.conn.rollback.assert_called_once()

    def test_stale_quote_rejected(self):
        r=self.request().model_copy(update={"quote_digest":"0"*64})
        with self.assertRaises(svc.ReturnConflict):
            svc.create_return(self.conn,ADMIN,r)
        self.header.assert_not_called()
        self.conn.rollback.assert_called_once()

    def test_revoked_admin(self):
        r=self.request()
        self.account.return_value["is_active"]=0
        with self.assertRaises(svc.ReturnForbidden):
            svc.create_return(self.conn,ADMIN,r)
        self.header.assert_not_called()

    def test_bad_ledger_rejected(self):
        r=self.request()
        self.ledger.return_value=[]
        with self.assertRaises(svc.ReturnConflict):
            svc.create_return(self.conn,ADMIN,r)
        self.header.assert_not_called()

    def test_overflow_rejected(self):
        r=self.request()
        self.product.return_value["stock_qty"]=2147483647
        with self.assertRaises(svc.ReturnConflict):
            svc.create_return(self.conn,ADMIN,r)
        self.header.assert_not_called()

    def test_movement_failure_rolls_back(self):
        r=self.request()
        self.movement.side_effect=RuntimeError("Injected")
        with self.assertRaises(RuntimeError):
            svc.create_return(self.conn,ADMIN,r)
        self.header.assert_called_once()
        self.stock.assert_called_once()
        self.conn.rollback.assert_called_once()
        self.conn.commit.assert_not_called()

    def test_saved_line_mismatch_rolls_back(self):
        r=self.request()
        self.read.return_value.items[0].refund_amount += D("1")
        with self.assertRaises(RuntimeError):
            svc.create_return(self.conn,ADMIN,r)
        self.conn.rollback.assert_called_once()
        self.conn.commit.assert_not_called()


class TestReturnSQL(unittest.TestCase):
    @patch("app.return_crud.execute_query",return_value=QueryResult(1,99))
    def test_parameterized_return_insert(self, execute):
        row={k:i for i,k in enumerate(db.RETURN_COLUMNS)}
        db.insert_return(MagicMock(in_transaction=True),row)
        self.assertIn("INSERT INTO `returns`",execute.call_args.args[1])
        self.assertEqual(execute.call_args.args[2],tuple(row[k] for k in db.RETURN_COLUMNS))

    @patch("app.return_crud.execute_query",return_value=QueryResult(0,None))
    def test_stock_guard(self,execute):
        with self.assertRaises(RuntimeError):
            db.restore_stock(MagicMock(in_transaction=True),4,20,29)

    @patch("app.return_crud.fetch_one",return_value={"total":0})
    @patch("app.return_crud.fetch_all",return_value=[])
    def test_parameterized_list(self,fetch,count):
        db.list_returns(None,ReturnQuery(invoice_id=1,return_type="partial"))
        self.assertEqual(fetch.call_args.args[2],(1,"partial",20,0))


class TestReturnAPI(unittest.TestCase):
    def setUp(self):
        self.conn=MagicMock(in_transaction=False)
        self.enterContext(patch("app.main.initialize_pool"))
        self.enterContext(patch("app.main.validate_auth_configuration"))
        old=app.dependency_overrides.copy()
        self.addCleanup(lambda:(app.dependency_overrides.clear(),app.dependency_overrides.update(old)))
        app.dependency_overrides[get_db_connection]=lambda:self.conn
        self.client=self.enterContext(TestClient(app))

    def authorize(self,user=ADMIN):
        app.dependency_overrides[get_current_user]=lambda:user

    def test_unauthenticated(self):
        self.assertEqual(self.client.get("/api/returns").status_code,401)

    def test_cashier_forbidden(self):
        self.authorize(CASHIER)
        self.assertEqual(self.client.get("/api/returns").status_code,403)
        self.assertEqual(self.client.post("/api/returns/quote",json=cart().model_dump(mode="json")).status_code,403)

    def test_invalid_return(self):
        self.authorize()
        with patch("app.services.return_service.quote_return") as quote:
            self.assertEqual(self.client.post("/api/returns/quote",json={"invoice_id":1}).status_code,422)
            quote.assert_not_called()

    def test_conflict_translation(self):
        self.authorize()
        with patch("app.services.return_service.quote_return",side_effect=svc.ReturnConflict("Excess")):
            self.assertEqual(self.client.post("/api/returns/quote",json=cart().model_dump(mode="json")).status_code,409)

    def test_missing_return(self):
        self.authorize()
        with patch("app.services.return_service.by_request",side_effect=svc.ReturnNotFound("Missing")):
            self.assertEqual(self.client.get("/api/returns/by-request/"+str(REQUEST)).status_code,404)


if __name__=="__main__":
    unittest.main()
