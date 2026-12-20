"""Admin reporting contracts. Business dates are inclusive IST calendar dates."""
from datetime import date
from decimal import Decimal
from typing import Annotated, Literal
from pydantic import Field, model_validator
from app.schemas import BaseSchema, PositiveID
from app.inventory_schemas import StockSummary

ZERO = Decimal("0.00")


class ReportPeriod(BaseSchema):
    date_from: date | None = None
    date_to: date | None = None

    @model_validator(mode="after")
    def check_period(self):
        if (self.date_from is None) != (self.date_to is None):
            raise ValueError("Provide both date_from and date_to, or neither")
        if self.date_from is not None:
            if self.date_from > self.date_to:
                raise ValueError("date_from cannot be later than date_to")
            if (self.date_to-self.date_from).days >= 366:
                raise ValueError("Report period cannot exceed 366 calendar days")
            if not date(1971,1,1) <= self.date_from <= self.date_to <= date(2037,12,31):
                raise ValueError("Report dates must be between 1971 and 2037")
        return self


class TopProductQuery(ReportPeriod):
    limit: int = Field(default=10, ge=1, le=100)
    sort: Literal["net_revenue", "net_quantity"] = "net_revenue"


class PeriodInfo(BaseSchema):
    date_from: date
    date_to: date
    timezone: Literal["Asia/Kolkata"] = "Asia/Kolkata"


class SalesMetrics(BaseSchema):
    invoice_count: int = 0
    return_count: int = 0
    cancellation_count: int = 0
    gross_subtotal: Decimal = ZERO
    sale_discounts: Decimal = ZERO
    sale_taxable: Decimal = ZERO
    sale_tax: Decimal = ZERO
    sale_round_off: Decimal = ZERO
    gross_billed: Decimal = ZERO
    returned_taxable: Decimal = ZERO
    returned_tax: Decimal = ZERO
    returned_round_off: Decimal = ZERO
    recorded_refunds: Decimal = ZERO
    net_taxable_sales: Decimal = ZERO
    net_tax: Decimal = ZERO
    net_billed: Decimal = ZERO
    collected_payments: Decimal = ZERO
    net_recorded_collections: Decimal = ZERO
    sold_base_qty: int = 0
    returned_base_qty: int = 0
    restocked_base_qty: int = 0
    not_restocked_base_qty: int = 0
    net_sold_base_qty: int = 0
    sale_cost: Decimal = ZERO
    restocked_cost: Decimal = ZERO
    net_estimated_cost: Decimal = ZERO
    estimated_gross_profit: Decimal = ZERO


class SalesReport(BaseSchema):
    period: PeriodInfo
    totals: SalesMetrics


class DailyRow(SalesMetrics):
    business_date: date


class DailyReport(SalesReport):
    days: list[DailyRow]


class ProductMetrics(BaseSchema):
    product_id: PositiveID
    sku: str
    product_name: str
    sold_base_qty: int
    returned_base_qty: int
    restocked_base_qty: int
    net_sold_base_qty: int
    sale_taxable: Decimal
    returned_taxable: Decimal
    net_taxable_sales: Decimal
    sale_cost: Decimal
    restocked_cost: Decimal
    estimated_gross_profit: Decimal


class TopProductReport(BaseSchema):
    period: PeriodInfo
    sort: Literal["net_revenue","net_quantity"]
    products: list[ProductMetrics]


class PaymentModeRow(BaseSchema):
    payment_mode: Literal["cash","upi","card"]
    payment_count: int = 0
    applied_amount: Decimal = ZERO
    cash_tendered: Decimal = ZERO
    change_returned: Decimal = ZERO


class PaymentsReport(BaseSchema):
    period: PeriodInfo
    modes: list[PaymentModeRow]
    total_applied: Decimal
    recorded_refunds: Decimal
    net_recorded_collections: Decimal


class ReceivableQuery(BaseSchema):
    page: int = Field(default=1, ge=1, le=2147483647)
    page_size: int = Field(default=20, ge=1, le=100)


class ReceivableSummary(BaseSchema):
    open_invoice_count: int
    total_outstanding: Decimal


class ReceivableRow(BaseSchema):
    invoice_id: PositiveID
    invoice_number: str
    customer_id: PositiveID | None
    customer_name: str
    grand_total: Decimal
    amount_paid: Decimal
    outstanding: Decimal


class ReceivableReport(ReceivableSummary):
    page: int
    page_size: int
    total_pages: int
    invoices: list[ReceivableRow]


class DashboardReport(BaseSchema):
    period: PeriodInfo
    sales: SalesMetrics
    daily_sales: list[DailyRow]
    top_products: list[ProductMetrics]
    inventory: StockSummary
    receivables: ReceivableSummary
    active_customers: int
