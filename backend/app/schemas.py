from datetime import datetime
from decimal import Decimal
from typing import Annotated

from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    StringConstraints,
    model_validator,
)

# ----------------------------------------
# Reusable validation types
# ----------------------------------------

CategoryName = Annotated[
    str,
    StringConstraints(min_length=1, max_length=100),
]

ProductName = Annotated[
    str,
    StringConstraints(min_length=1, max_length=200),
]

SKU = Annotated[
    str,
    StringConstraints(min_length=1, max_length=100),
]

Barcode = Annotated[
    str,
    StringConstraints(min_length=1, max_length=100),
]

BrandName = Annotated[
    str,
    StringConstraints(min_length=1, max_length=100),
]

UnitName = Annotated[
    str,
    StringConstraints(min_length=1, max_length=30),
]

HSNCode = Annotated[
    str,
    StringConstraints(
        pattern=r"^\d{4}(\d{2}){0,2}$"
    ),
]

Money = Annotated[
    Decimal,
    Field(
        ge=0,
        max_digits=12,
        decimal_places=2,
        allow_inf_nan=False,
    ),
]

TaxRate = Annotated[
    Decimal,
    Field(
        ge=0,
        le=100,
        max_digits=5,
        decimal_places=2,
        allow_inf_nan=False,
    ),
]

StockQuantity = Annotated[
    int,
    Field(ge=0, le=2147483647, strict=True),
]

PositiveID = Annotated[
    int,
    Field(gt=0, le=18446744073709551615, strict=True),
]


# ----------------------------------------
# Base schema
# ----------------------------------------

class BaseSchema(BaseModel):

    model_config = ConfigDict(
        str_strip_whitespace=True,
        extra="forbid",
        validate_default=True,
    )

# ----------------------------------------
# Category schemas
# ----------------------------------------

class CategoryBase(BaseSchema):
    name: CategoryName


class CategoryCreate(CategoryBase):
    pass


class CategoryResponse(CategoryBase):
    id: PositiveID
    created_at: datetime


# ----------------------------------------
# Product schemas
# ----------------------------------------

class ProductBase(BaseSchema):

    sku: SKU
    barcode: Barcode | None = None

    name: ProductName
    category_id: PositiveID
    brand: BrandName | None = None

    unit: UnitName = "piece"
    hsn_code: HSNCode | None = None

    cost_price: Money
    selling_price: Money
    tax_rate: TaxRate = Decimal("0.00")

    stock_qty: StockQuantity = 0
    low_stock_threshold: StockQuantity = 10

    is_active: bool = True

class ProductCreate(ProductBase):
    pass


class ProductUpdate(BaseSchema):

    sku: SKU | None = None
    barcode: Barcode | None = None

    name: ProductName | None = None
    category_id: PositiveID | None = None
    brand: BrandName | None = None

    unit: UnitName | None = None
    hsn_code: HSNCode | None = None

    cost_price: Money | None = None
    selling_price: Money | None = None
    tax_rate: TaxRate | None = None

    low_stock_threshold: StockQuantity | None = None

    is_active: bool | None = None

    @model_validator(mode="after")
    def validate_update(self):

        if not self.model_fields_set:
            raise ValueError(
                "At least one field must be provided"
            )

        nullable_fields = {
            "barcode",
            "brand",
            "hsn_code",
        }

        for field in self.model_fields_set:

            if (
                field not in nullable_fields
                and getattr(self, field) is None
            ):
                raise ValueError(
                    f"{field} cannot be null"
                )

        return self

class ProductResponse(ProductBase):

    id: PositiveID
    category_name: CategoryName

    created_at: datetime
    updated_at: datetime

    is_low_stock: bool


class CategoryBase(BaseSchema):
    name: CategoryName


class CategoryCreate(CategoryBase):
    pass


class CategoryResponse(CategoryBase):
    id: PositiveID
    created_at: datetime

# ----------------------------------------
# Category schemas
# ----------------------------------------

class CategoryBase(BaseSchema):
    name: CategoryName


class CategoryCreate(CategoryBase):
    pass


class CategoryUpdate(CategoryBase):
    pass


class CategoryResponse(CategoryBase):
    id: PositiveID
    created_at: datetime


# ========================================
# PRODUCT QUERY PARAMETERS
# ========================================

class ProductQueryParams(BaseSchema):

    page: int = Field(
        default=1,
        ge=1,
        le=2147483647,
    )

    page_size: int = Field(
        default=20,
        ge=1,
        le=100,
    )

    category_id: int | None = Field(
        default=None,
        gt=0,
        le=18446744073709551615,
    )

    is_active: bool = True

    search: ProductName | None = None

    @property
    def offset(self) -> int:
        return (self.page - 1) * self.page_size

# ========================================
# PRODUCT PAGINATION RESPONSE
# ========================================

class ProductListResponse(BaseSchema):

    total: int = Field(ge=0)

    page: int = Field(ge=1)

    page_size: int = Field(
        ge=1,
        le=100,
    )

    total_pages: int = Field(ge=0)

    has_next: bool

    has_previous: bool

    products: list[ProductResponse]



class ProductUpdate(BaseSchema):

    sku: SKU | None = None
    barcode: Barcode | None = None
    name: ProductName | None = None
    category_id: PositiveID | None = None
    brand: BrandName | None = None
    unit: UnitName | None = None
    hsn_code: HSNCode | None = None
    cost_price: Money | None = None
    selling_price: Money | None = None
    tax_rate: TaxRate | None = None
    low_stock_threshold: StockQuantity | None = None
    is_active: bool | None = None

    @model_validator(mode="after")
    def validate_update(self):

        if not self.model_fields_set:
            raise ValueError(
                "At least one field must be provided"
            )

        nullable_fields = {
            "barcode",
            "brand",
            "hsn_code",
        }

        for field in self.model_fields_set:

            if (
                field not in nullable_fields
                and getattr(self, field) is None
            ):
                raise ValueError(
                    f"{field} cannot be null"
                )

        return self
