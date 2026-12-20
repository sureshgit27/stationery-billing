"""Reporting dates, arithmetic, SQL and API tests. No actual MySQL connection."""
from datetime import date,datetime
from decimal import Decimal as D
import unittest
from unittest.mock import MagicMock,patch

from fastapi.testclient import TestClient
from pydantic import ValidationError
from app.auth_schemas import UserResponse
from app.database import get_db_connection
from app.dependencies import get_current_user
from app.main import app
from app import report_crud as db
from app.report_schemas import ReportPeriod,TopProductQuery,ReceivableQuery,ReceivableSummary
from app.services import report_service as svc

PERIOD=ReportPeriod(date_from="2026-12-18",date_to="2026-12-20")
ADMIN=UserResponse(id=1,username="admin",role="admin",is_active=True,created_at=None)
CASHIER=UserResponse(id=2,username="cashier",role="cashier",is_active=True,created_at=None)
FIRST=date(2026,12,18)
LAST=date(2026,12,20)
GROUPS=[
    [{"business_date":FIRST,"invoice_count":2,"gross_subtotal":D("120"),"sale_discounts":D("10"),
      "sale_taxable":D("110"),"sale_tax":D("19.80"),"sale_round_off":D("0.20"),"gross_billed":D("130")}],
    [{"business_date":LAST,"return_count":1,"cancellation_count":0,"recorded_refunds":D("30")}],
    [{"business_date":FIRST,"sold_base_qty":10,"sale_cost":D("50")}],
    [{"business_date":LAST,"returned_base_qty":3,"restocked_base_qty":2,"returned_taxable":D("25"),
      "returned_tax":D("4.50"),"restocked_cost":D("10")}],
    [{"business_date":FIRST,"collected_payments":D("100")}],
]


class TestPeriod(unittest.TestCase):
    def test_ist_utc_bounds(self):
        self.assertEqual(svc.utc_bounds(svc.resolve_period(PERIOD)),
                         (datetime(2026,12,17,18,30),datetime(2026,12,20,18,30)))

    def test_same_day_valid(self):
        p=ReportPeriod(date_from="2026-12-19",date_to="2026-12-19")
        start,end=svc.utc_bounds(svc.resolve_period(p))
        self.assertEqual((end-start).days,1)

    def test_missing_or_invalid_dates(self):
        for data in ({"date_from":"2026-12-18"},{"date_to":"2026-12-18"},
                     {"date_from":"2026-12-19","date_to":"2026-12-18"},
                     {"date_from":"2024-01-01","date_to":"2026-01-01"},
                     {"date_from":"1960-01-01","date_to":"1960-01-02"}):
            with self.subTest(data=data),self.assertRaises(ValidationError):
                ReportPeriod(**data)

    def test_default_seven_days(self):
        p=svc.resolve_period(ReportPeriod())
        self.assertEqual((p.date_to-p.date_from).days,6)

    def test_top_limit(self):
        with self.assertRaises(ValidationError):
            TopProductQuery(limit=101)


class TestReportMath(unittest.TestCase):
    @patch("app.report_crud.daily_groups",return_value=GROUPS)
    def test_event_based_and_separate_aggregates(self,groups):
        report=svc.build_daily(None,svc.resolve_period(PERIOD))
        self.assertEqual(report.totals.invoice_count,2)
        self.assertEqual(report.totals.return_count,1)
        self.assertEqual(report.totals.net_billed,D("100"))
        self.assertEqual(report.totals.net_taxable_sales,D("85"))
        self.assertEqual(report.totals.net_tax,D("15.30"))
        self.assertEqual(report.totals.returned_round_off,D("0.50"))
        self.assertEqual(report.totals.net_recorded_collections,D("70"))
        self.assertEqual(report.totals.net_sold_base_qty,7)

    @patch("app.report_crud.daily_groups",return_value=GROUPS)
    def test_estimated_profit_restocks_only_saleable(self,groups):
        totals=svc.build_daily(None,svc.resolve_period(PERIOD)).totals
        self.assertEqual(totals.not_restocked_base_qty,1)
        self.assertEqual(totals.net_estimated_cost,D("40"))
        self.assertEqual(totals.estimated_gross_profit,D("45"))

    @patch("app.report_crud.daily_groups",return_value=GROUPS)
    def test_zero_fills_and_negative_return_day(self,groups):
        days=svc.build_daily(None,svc.resolve_period(PERIOD)).days
        self.assertEqual(len(days),3)
        self.assertEqual(days[1].net_billed,D(0))
        self.assertEqual(days[2].net_billed,D("-30"))
        self.assertEqual(days[2].net_sold_base_qty,-3)

    @patch("app.report_crud.daily_groups",return_value=[[],[],[],[],[]])
    def test_empty_report_zero(self,groups):
        report=svc.build_daily(None,svc.resolve_period(PERIOD))
        self.assertEqual(report.totals.estimated_gross_profit,D(0))
        self.assertEqual(report.totals.invoice_count,0)
        self.assertEqual(len(report.days),3)

    @patch("app.report_crud.daily_groups",return_value=[[{"business_date":date(2026,12,21),"invoice_count":1}]])
    def test_out_of_period_rejected(self,groups):
        with self.assertRaises(RuntimeError):
            svc.build_daily(None,svc.resolve_period(PERIOD))

    @patch("app.report_crud.refunds",return_value=D("30"))
    @patch("app.report_crud.payment_modes",return_value=[{"payment_mode":"cash","payment_count":1,"applied_amount":D("100"),
                                                     "cash_tendered":D("120"),"change_returned":D("20")}])
    def test_payment_breakdown_manual_refunds_unattributed(self,modes,refunds):
        r=svc.build_payments(None,svc.resolve_period(PERIOD))
        self.assertEqual([x.payment_mode for x in r.modes],["cash","upi","card"])
        self.assertEqual(r.total_applied,D("100"))
        self.assertEqual(r.net_recorded_collections,D("70"))
        self.assertEqual(r.modes[0].change_returned,D("20"))
        self.assertEqual(r.modes[1].applied_amount,D(0))


class TestReportSQL(unittest.TestCase):
    @patch("app.report_crud.fetch_all",return_value=[])
    def test_daily_queries_parameterized_and_separate(self,fetch):
        bounds=svc.utc_bounds(svc.resolve_period(PERIOD))
        self.assertEqual(db.daily_groups(None,bounds),[[]]*5)
        self.assertEqual(fetch.call_count,5)
        for call in fetch.call_args_list:
            self.assertEqual(call.args[2],bounds)
            self.assertIn("created_at >= %s",call.args[1])
            self.assertIn("created_at < %s",call.args[1])

    @patch("app.report_crud.fetch_all",return_value=[])
    def test_top_sort_whitelist(self,fetch):
        bounds=svc.utc_bounds(svc.resolve_period(PERIOD))
        db.top_products(None,bounds,"net_quantity",5)
        self.assertIn("ORDER BY net_sold_base_qty DESC",fetch.call_args.args[1])
        self.assertIn("UNION SELECT",fetch.call_args.args[1])
        self.assertEqual(fetch.call_args.args[2],(*bounds,*bounds,5))
        with self.assertRaises(KeyError):
            db.top_products(None,bounds,"unsafe",5)

    @patch("app.report_crud.receivable_summary",return_value=ReceivableSummary(open_invoice_count=1,total_outstanding=D("50")))
    @patch("app.report_crud.fetch_all",return_value=[dict(invoice_id=1,invoice_number="POS-X",customer_id=1,
        customer_name="A",grand_total=D("100"),amount_paid=D("50"),outstanding=D("50"))])
    def test_paged_receivables(self,fetch,summary):
        result=db.receivables(None,ReceivableQuery(page=1,page_size=10))
        self.assertEqual(result.total_outstanding,D("50"))
        self.assertEqual(result.total_pages,1)
        self.assertEqual(fetch.call_args.args[2],(10,0))


class TestReadTransactions(unittest.TestCase):
    @patch("app.report_crud.daily_groups",return_value=GROUPS)
    def test_read_only_rollback(self,groups):
        conn=MagicMock(in_transaction=False)
        svc.daily(conn,PERIOD)
        conn.start_transaction.assert_called_once_with(isolation_level="REPEATABLE READ",readonly=True)
        conn.rollback.assert_called_once()
        conn.commit.assert_not_called()

    @patch("app.report_crud.daily_groups",side_effect=RuntimeError("Injected"))
    def test_failure_rolls_back(self,groups):
        conn=MagicMock(in_transaction=False)
        with self.assertRaises(RuntimeError):
            svc.daily(conn,PERIOD)
        conn.rollback.assert_called_once()
        conn.commit.assert_not_called()

    def test_busy_connection_not_touched(self):
        conn=MagicMock(in_transaction=True)
        with self.assertRaises(RuntimeError):
            svc.daily(conn,PERIOD)
        conn.start_transaction.assert_not_called()
        conn.rollback.assert_not_called()


class TestReportsAPI(unittest.TestCase):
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

    def test_authentication_required(self):
        for endpoint in ("sales","daily-sales","top-products","payments","receivables","dashboard"):
            self.assertEqual(self.client.get("/api/reports/"+endpoint).status_code,401)

    def test_admin_required(self):
        self.authorize(CASHIER)
        self.assertEqual(self.client.get("/api/reports/dashboard").status_code,403)

    def test_invalid_period(self):
        self.authorize()
        self.assertEqual(self.client.get("/api/reports/sales?date_from=2026-12-19").status_code,422)
        self.assertEqual(self.client.get("/api/reports/top-products?limit=101").status_code,422)

    @patch("app.report_crud.daily_groups",return_value=GROUPS)
    def test_sales_response(self,groups):
        self.authorize()
        response=self.client.get("/api/reports/sales",params=PERIOD.model_dump(mode="json"))
        self.assertEqual(response.status_code,200,response.text)
        self.assertEqual(D(response.json()["totals"]["net_billed"]),D("100"))

    @patch("app.report_crud.daily_groups",return_value=GROUPS)
    def test_daily_response(self,groups):
        self.authorize()
        response=self.client.get("/api/reports/daily-sales",params=PERIOD.model_dump(mode="json"))
        self.assertEqual(response.status_code,200,response.text)
        self.assertEqual(len(response.json()["days"]),3)

    @patch("app.report_crud.daily_groups",return_value=GROUPS)
    @patch("app.report_crud.top_products",return_value=[])
    @patch("app.report_crud.receivable_summary",return_value=ReceivableSummary(open_invoice_count=0,total_outstanding=D(0)))
    @patch("app.report_crud.active_customers",return_value=2)
    @patch("app.inventory_crud.summary",return_value=dict(total_products=10,active_products=10,inactive_products=0,
            active_low_stock_products=2,active_out_of_stock_products=0,total_stock=678,active_stock=678,
            inventory_valuation=D("15710.00"),active_inventory_valuation=D("15710.00")))
    def test_dashboard_consistent_snapshot(self,*mocks):
        self.authorize()
        r=self.client.get("/api/reports/dashboard",params=PERIOD.model_dump(mode="json"))
        self.assertEqual(r.status_code,200,r.text)
        self.assertEqual(r.json()["inventory"]["total_stock"],678)
        self.assertEqual(r.json()["active_customers"],2)
        self.conn.start_transaction.assert_called_once()
        self.conn.rollback.assert_called_once()


if __name__=="__main__":
    unittest.main()
