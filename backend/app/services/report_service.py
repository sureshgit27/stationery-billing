"""Consistent read-only management reports; no financial posting."""
from contextlib import contextmanager
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal

from app import report_crud as db,inventory_crud
from app.report_schemas import (
    PeriodInfo,SalesMetrics,DailyRow,DailyReport,SalesReport,TopProductReport,
    PaymentsReport,PaymentModeRow,DashboardReport,
)

IST=timezone(timedelta(hours=5,minutes=30))
ZERO=Decimal("0.00")
# Only raw database event fields can enter the derived totals.
RAW_FIELDS=("invoice_count","return_count","cancellation_count","gross_subtotal","sale_discounts",
            "sale_taxable","sale_tax","sale_round_off","gross_billed","returned_taxable","returned_tax",
            "recorded_refunds","collected_payments","sold_base_qty","returned_base_qty","restocked_base_qty",
            "sale_cost","restocked_cost")
COUNT_FIELDS={"invoice_count","return_count","cancellation_count","sold_base_qty","returned_base_qty","restocked_base_qty"}


def resolve_period(params):
    today=datetime.now(IST).date()
    return PeriodInfo(date_from=params.date_from or today-timedelta(days=6),date_to=params.date_to or today)


def utc_bounds(period):
    def midnight(day):
        # mysql.connector receives naive UTC datetimes in the UTC session.
        return datetime.combine(day,datetime.min.time(),IST).astimezone(timezone.utc).replace(tzinfo=None)
    return midnight(period.date_from),midnight(period.date_to+timedelta(days=1))


@contextmanager
def snapshot(conn):
    if conn.in_transaction:
        raise RuntimeError("Report requires fresh database connection")
    conn.start_transaction(isolation_level="REPEATABLE READ",readonly=True)
    try:
        yield
    finally:
        conn.rollback()


def _raw_zero():
    return {k:0 if k in COUNT_FIELDS else ZERO for k in RAW_FIELDS}


def derive(raw):
    r={**_raw_zero(),**raw}
    return SalesMetrics(**r,returned_round_off=r["recorded_refunds"]-r["returned_taxable"]-r["returned_tax"],
                        net_taxable_sales=r["sale_taxable"]-r["returned_taxable"],
                        net_tax=r["sale_tax"]-r["returned_tax"],
                        net_billed=r["gross_billed"]-r["recorded_refunds"],
                        net_recorded_collections=r["collected_payments"]-r["recorded_refunds"],
                        not_restocked_base_qty=r["returned_base_qty"]-r["restocked_base_qty"],
                        net_sold_base_qty=r["sold_base_qty"]-r["returned_base_qty"],
                        net_estimated_cost=r["sale_cost"]-r["restocked_cost"],
                        estimated_gross_profit=r["sale_taxable"]-r["returned_taxable"]-r["sale_cost"]+r["restocked_cost"])


def build_daily(conn,period):
    # Also callable inside a rollback-only test transaction containing temp rows.
    daily={period.date_from+timedelta(days=n):_raw_zero()
           for n in range((period.date_to-period.date_from).days+1)}
    for group in db.daily_groups(conn,utc_bounds(period)):
        for row in group:
            day=row["business_date"]
            if isinstance(day,str):
                day=date.fromisoformat(day)
            if day not in daily:
                raise RuntimeError("Database returned an event outside report period")
            for field in RAW_FIELDS:
                if field in row:
                    raw=row[field]
                    daily[day][field]+=int(raw or 0) if field in COUNT_FIELDS else Decimal(raw or 0)
    totals=_raw_zero()
    data=[]
    for day,raw in daily.items():
        for field in RAW_FIELDS:
            totals[field]+=raw[field]
        data.append(DailyRow(business_date=day,**derive(raw).model_dump()))
    return DailyReport(period=period,totals=derive(totals),days=data)


def daily(conn,params):
    with snapshot(conn):
        return build_daily(conn,resolve_period(params))


def sales(conn,params):
    report=daily(conn,params)
    return SalesReport(period=report.period,totals=report.totals)


def top(conn,params):
    period=resolve_period(params)
    with snapshot(conn):
        return TopProductReport(period=period,sort=params.sort,products=db.top_products(conn,utc_bounds(period),params.sort,params.limit))


def build_payments(conn,period):
    bounds=utc_bounds(period)
    rows={r["payment_mode"]:PaymentModeRow.model_validate(r) for r in db.payment_modes(conn,bounds)}
    modes=[rows.get(mode,PaymentModeRow(payment_mode=mode)) for mode in ("cash","upi","card")]
    total=sum((r.applied_amount for r in modes),ZERO)
    refunds=Decimal(db.refunds(conn,bounds))
    return PaymentsReport(period=period,modes=modes,total_applied=total,recorded_refunds=refunds,
                          net_recorded_collections=total-refunds)


def payments(conn,params):
    with snapshot(conn):
        return build_payments(conn,resolve_period(params))


def receivables(conn,params):
    with snapshot(conn):
        return db.receivables(conn,params)


def dashboard(conn,params):
    period=resolve_period(params)
    with snapshot(conn):
        report=build_daily(conn,period)
        return DashboardReport(period=period,sales=report.totals,daily_sales=report.days,
                               top_products=db.top_products(conn,utc_bounds(period),"net_revenue",10),
                               inventory=inventory_crud.summary(conn),receivables=db.receivable_summary(conn),
                               active_customers=db.active_customers(conn))
