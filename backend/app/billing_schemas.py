"""POS input contracts and public, historical invoice DTOs."""
from datetime import datetime
from decimal import Decimal
from typing import Annotated, Literal
from uuid import UUID

from pydantic import Field, StringConstraints, model_validator

from app.schemas import BaseSchema, PositiveID

Money = Annotated[Decimal, Field(ge=0, max_digits=14, decimal_places=2, allow_inf_nan=False)]
Quantity = Annotated[int, Field(gt=0, le=2147483647, strict=True)]
StateCode = Annotated[str, StringConstraints(pattern=r"^[0-9]{2}$")]
PriceMode = Literal["inclusive", "exclusive"]
TenderMode = Literal["cash", "upi", "card"]
PaymentMode = Literal["cash", "upi", "card", "split", "credit"]
InvoiceStatus = Literal["completed", "partially_returned", "returned", "cancelled"]
PaymentStatus = Literal["paid", "partial", "unpaid"]


class Discount(BaseSchema):
    kind: Literal["percent", "fixed"] = "fixed"
    value: Money = Decimal("0.00")

    @model_validator(mode="after")
    def check_percent(self):
        if self.kind == "percent" and self.value > 100:
            raise ValueError("Percentage discount cannot exceed 100")
        return self


class CartItem(BaseSchema):
    product_id: PositiveID
    product_unit_id: PositiveID | None = None
    quantity: Quantity
    discount: Discount = Field(default_factory=Discount)


class CartRequest(BaseSchema):
    items: list[CartItem] = Field(min_length=1, max_length=100)
    customer_id: PositiveID | None = None
    place_of_supply: StateCode | None = None
    bill_discount: Discount = Field(default_factory=Discount)
    round_to_rupee: Annotated[bool, Field(strict=True)] = False

    @model_validator(mode="after")
    def unique_lines(self):
        keys = [(line.product_id, line.product_unit_id) for line in self.items]
        if len(set(keys)) != len(keys):
            raise ValueError("Combine quantities of identical product/unit lines")
        return self


class PaymentInput(BaseSchema):
    payment_mode: TenderMode
    # Amount applied to the invoice, not cash received before change.
    amount: Money = Field(gt=0)
    amount_tendered: Money | None = None
    transaction_reference: Annotated[str, StringConstraints(min_length=1, max_length=150)] | None = None

    @model_validator(mode="after")
    def check_tender(self):
        if self.payment_mode == "cash":
            if self.amount_tendered is not None and self.amount_tendered < self.amount:
                raise ValueError("Cash tendered cannot be less than payment amount")
        elif self.amount_tendered is not None:
            raise ValueError("Only cash can have an amount tendered")
        return self


class CheckoutRequest(BaseSchema):
    # Retain this UUID for a retry; never generate a fresh one for an uncertain commit.
    checkout_id: UUID
    cart: CartRequest
    quote_digest: Annotated[str, StringConstraints(pattern=r"^[a-f0-9]{64}$")]
    payments: list[PaymentInput] = Field(default_factory=list, max_length=10)
    allow_credit: Annotated[bool, Field(strict=True)] = False


class LineAmounts(BaseSchema):
    subtotal: Decimal
    item_discount: Decimal
    bill_discount_share: Decimal
    taxable_amount: Decimal
    tax_rate: Decimal
    cgst_amount: Decimal
    sgst_amount: Decimal
    igst_amount: Decimal
    tax_amount: Decimal
    total_price: Decimal


class QuotedItem(LineAmounts):
    product_id: PositiveID
    product_unit_id: PositiveID | None
    product_name: str
    sku: str
    hsn_code: str | None
    unit_name: str
    quantity: Quantity
    conversion_factor: Quantity
    base_quantity: Quantity
    unit_price: Decimal  # catalog price per sold unit, in configured pricing mode
    catalog_subtotal: Decimal
    catalog_item_discount: Decimal
    catalog_bill_discount: Decimal


class Totals(BaseSchema):
    subtotal: Decimal
    item_discount_amount: Decimal
    bill_discount_amount: Decimal
    discount_amount: Decimal
    taxable_amount: Decimal
    cgst_amount: Decimal
    sgst_amount: Decimal
    igst_amount: Decimal
    tax_amount: Decimal
    round_off: Decimal
    grand_total: Decimal


class CustomerSnapshot(BaseSchema):
    customer_id: PositiveID | None
    customer_name: str
    customer_gstin: str | None
    customer_address: str | None
    place_of_supply: StateCode


class Quote(Totals, CustomerSnapshot):
    price_mode: PriceMode
    shop_state_code: StateCode
    items: list[QuotedItem]
    quote_digest: str


class PublicInvoice(Totals):
    id: PositiveID
    invoice_number: str
    customer_id: PositiveID | None
    user_id: PositiveID
    customer_name: str
    customer_gstin: str | None
    customer_address: str | None
    place_of_supply: str | None
    payment_mode: PaymentMode
    amount_paid: Decimal
    change_returned: Decimal
    payment_status: PaymentStatus
    status: InvoiceStatus
    created_at: datetime | None


class InvoiceItem(LineAmounts):
    id: PositiveID
    invoice_id: PositiveID
    product_id: PositiveID
    product_unit_id: PositiveID | None
    product_name: str
    sku: str
    hsn_code: str | None
    unit_name: str
    quantity: Quantity
    conversion_factor: Quantity
    base_quantity: Quantity
    unit_price: Decimal


class PaymentRecord(BaseSchema):
    id: PositiveID
    invoice_id: PositiveID
    payment_mode: TenderMode
    amount: Decimal
    amount_tendered: Decimal | None
    change_returned: Decimal
    transaction_reference: str | None
    created_at: datetime | None


class InvoiceDetail(PublicInvoice):
    items: list[InvoiceItem]
    payments: list[PaymentRecord]


class InvoiceQuery(BaseSchema):
    page: int = Field(default=1, ge=1, le=2147483647)
    page_size: int = Field(default=20, ge=1, le=100)
    customer_id: int | None = Field(default=None, gt=0, le=18446744073709551615)
    status: InvoiceStatus | None = None
    payment_status: PaymentStatus | None = None


class InvoiceList(BaseSchema):
    total: int
    page: int
    page_size: int
    total_pages: int
    invoices: list[PublicInvoice]


class CatalogMatch(BaseSchema):
    product_id: PositiveID
    product_unit_id: PositiveID | None
    product_name: str
    brand: str | None
    sku: str
    barcode: str | None
    unit_name: str
    conversion_factor: Quantity
    selling_price: Decimal
    tax_rate: Decimal
    available_quantity: int
