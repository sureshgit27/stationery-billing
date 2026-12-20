"""Historical returns and cancellation contracts."""
from datetime import datetime
from decimal import Decimal
from typing import Annotated, Literal
from uuid import UUID

from pydantic import Field, StringConstraints, model_validator

from app.schemas import BaseSchema, PositiveID, StockQuantity
from app.billing_schemas import Quantity, InvoiceStatus

ReturnType = Literal["partial", "full", "cancellation"]


class ReturnLineInput(BaseSchema):
    invoice_item_id: PositiveID
    quantity: Quantity  # sold units, e.g. box count
    restock_quantity: StockQuantity  # base units, may be less than returned quantity


class ReturnCart(BaseSchema):
    invoice_id: PositiveID
    operation: Literal["return", "cancellation"] = "return"
    items: list[ReturnLineInput] = Field(default_factory=list, max_length=100)

    @model_validator(mode="after")
    def verify_items(self):
        if self.operation == "cancellation":
            if self.items:
                raise ValueError("Cancellation automatically returns every sold line and restocks all base units")
        elif not self.items:
            raise ValueError("Select at least one return line")
        ids = [item.invoice_item_id for item in self.items]
        if len(ids) != len(set(ids)):
            raise ValueError("Return item IDs must be unique")
        return self


class CreateReturn(BaseSchema):
    request_id: UUID
    cart: ReturnCart
    quote_digest: Annotated[str, StringConstraints(pattern=r"^[a-f0-9]{64}$")]
    reason: Annotated[str, StringConstraints(min_length=1, max_length=255)]


class AvailableLine(BaseSchema):
    invoice_item_id: PositiveID
    product_id: PositiveID
    product_unit_id: PositiveID | None
    product_name: str
    unit_name: str
    conversion_factor: Quantity
    quantity_sold: Quantity
    quantity_returned: StockQuantity
    quantity_remaining: StockQuantity
    refundable_remaining: Decimal


class ReturnAvailability(BaseSchema):
    invoice_id: PositiveID
    invoice_number: str
    invoice_status: InvoiceStatus
    payment_status: Literal["paid", "partial", "unpaid"]
    refund_supported: bool
    cancellation_allowed: bool
    refunded_amount: Decimal
    refundable_remaining: Decimal
    items: list[AvailableLine]


class QuotedReturnLine(BaseSchema):
    invoice_item_id: PositiveID
    product_id: PositiveID
    product_unit_id: PositiveID | None
    product_name: str
    unit_name: str
    conversion_factor: Quantity
    quantity: Quantity
    base_quantity: Quantity
    restock_quantity: StockQuantity
    taxable_amount: Decimal
    tax_amount: Decimal
    refund_amount: Decimal


class ReturnQuote(BaseSchema):
    invoice_id: PositiveID
    invoice_number: str
    return_type: ReturnType
    invoice_status: InvoiceStatus
    resulting_invoice_status: InvoiceStatus
    prior_returned_quantity: int
    prior_refund_amount: Decimal
    refund_amount: Decimal
    items: list[QuotedReturnLine]
    quote_digest: str


class ReturnRecord(BaseSchema):
    id: PositiveID
    return_number: str
    invoice_id: PositiveID
    user_id: PositiveID
    return_type: ReturnType
    reason: str
    refund_amount: Decimal
    created_at: datetime | None


class SavedReturnLine(BaseSchema):
    id: PositiveID
    return_id: PositiveID
    invoice_item_id: PositiveID
    quantity: Quantity
    base_quantity: Quantity
    restock_quantity: StockQuantity
    taxable_amount: Decimal
    tax_amount: Decimal
    refund_amount: Decimal


class ReturnDetail(ReturnRecord):
    items: list[SavedReturnLine]


class ReturnQuery(BaseSchema):
    invoice_id: Annotated[int, Field(gt=0, le=18446744073709551615)] | None = None
    return_type: ReturnType | None = None
    page: int = Field(default=1, ge=1, le=2147483647)
    page_size: int = Field(default=20, ge=1, le=100)


class ReturnList(BaseSchema):
    total: int
    page: int
    page_size: int
    total_pages: int
    returns: list[ReturnRecord]
