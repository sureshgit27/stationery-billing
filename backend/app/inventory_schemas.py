"""Stock operations, valuation and append-only ledger contracts."""
from datetime import date, datetime
from decimal import Decimal
from typing import Annotated, Literal

from pydantic import Field, StringConstraints, model_validator

from app.schemas import BaseSchema, PositiveID, StockQuantity

MAX_STOCK = 2147483647
MovementType = Literal["opening", "purchase", "sale", "return", "cancellation", "adjustment"]
QueryID = Annotated[int, Field(gt=0, le=18446744073709551615)]
SearchText = Annotated[str, StringConstraints(min_length=1, max_length=200)]


class StockChange(BaseSchema):
    product_id: PositiveID
    movement_type: Literal["purchase", "adjustment"]
    # Quantity is in base units unless product_unit_id (purchase only) is provided.
    quantity_change: Annotated[int, Field(strict=True, ge=-MAX_STOCK, le=MAX_STOCK)]
    product_unit_id: PositiveID | None = None
    expected_stock: StockQuantity
    expected_last_movement_id: PositiveID | None
    remarks: Annotated[str, StringConstraints(min_length=1, max_length=255)]

    @model_validator(mode="after")
    def validate_change(self):
        if self.quantity_change == 0:
            raise ValueError("Stock change cannot be zero")
        if self.movement_type == "purchase" and self.quantity_change < 0:
            raise ValueError("Purchase quantity must be positive")
        if self.movement_type == "adjustment" and self.product_unit_id is not None:
            raise ValueError("Manual adjustments must use base units")
        return self


class Pagination(BaseSchema):
    page: int = Field(default=1, ge=1, le=2147483647)
    page_size: int = Field(default=20, ge=1, le=100)

    @property
    def offset(self):
        return (self.page - 1) * self.page_size


class StockQuery(Pagination):
    is_active: bool | None = True
    category_id: QueryID | None = None
    low_stock: bool | None = None
    search: SearchText | None = None


class MovementQuery(Pagination):
    product_id: QueryID | None = None
    movement_type: MovementType | None = None
    invoice_id: QueryID | None = None
    return_id: QueryID | None = None
    date_from: date | None = None
    date_to: date | None = None

    @model_validator(mode="after")
    def verify_dates(self):
        # UTC dates, date_to is exclusive.
        if self.date_from and self.date_to and self.date_from >= self.date_to:
            raise ValueError("date_from must be earlier than exclusive date_to")
        return self


class ReconciliationQuery(Pagination):
    product_id: QueryID | None = None
    mismatches_only: bool = False


class StockRow(BaseSchema):
    product_id: PositiveID
    sku: str
    product_name: str
    category_id: PositiveID
    base_unit: str
    stock_qty: StockQuantity
    low_stock_threshold: StockQuantity
    last_movement_id: PositiveID | None
    is_active: bool
    is_low_stock: bool
    cost_price: Decimal
    stock_value: Decimal


class Page(BaseSchema):
    total: int = Field(ge=0)
    page: int
    page_size: int
    total_pages: int


class StockList(Page):
    products: list[StockRow]


class StockSummary(BaseSchema):
    total_products: int
    active_products: int
    inactive_products: int
    active_low_stock_products: int
    active_out_of_stock_products: int
    total_stock: int
    active_stock: int
    inventory_valuation: Decimal
    active_inventory_valuation: Decimal


class Movement(BaseSchema):
    id: PositiveID
    product_id: PositiveID
    invoice_id: PositiveID | None
    return_id: PositiveID | None
    user_id: PositiveID | None
    movement_type: MovementType
    quantity_change: int
    stock_before: StockQuantity
    stock_after: StockQuantity
    remarks: str | None
    created_at: datetime | None


class MovementList(Page):
    movements: list[Movement]


class ReconciliationRow(BaseSchema):
    product_id: PositiveID
    sku: str
    product_name: str
    stock_qty: StockQuantity
    movement_count: int
    ledger_quantity: int
    broken_chain_count: int
    in_sync: bool


class ReconciliationList(Page):
    mismatched_products: int
    products: list[ReconciliationRow]
