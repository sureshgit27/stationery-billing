"""Validation for product unit variations (stock remains on products)."""
from typing import Annotated

from pydantic import Field, computed_field, model_validator

from app.schemas import (
    Barcode, BaseSchema, Money, PositiveID, ProductName, SKU,
    StockQuantity, UnitName,
)

ConversionFactor = Annotated[int, Field(gt=0, le=2147483647, strict=True)]


class ProductUnitCreate(BaseSchema):
    sku: SKU
    barcode: Barcode | None = None
    unit_name: UnitName
    conversion_factor: ConversionFactor = 1
    selling_price: Money
    is_active: bool = True


class ProductUnitUpdate(BaseSchema):
    sku: SKU | None = None
    barcode: Barcode | None = None
    unit_name: UnitName | None = None
    conversion_factor: ConversionFactor | None = None
    selling_price: Money | None = None
    is_active: bool | None = None

    @model_validator(mode="after")
    def validate_update(self):
        if not self.model_fields_set:
            raise ValueError("At least one field must be provided")
        for name in self.model_fields_set - {"barcode"}:
            if getattr(self, name) is None:
                raise ValueError(f"{name} cannot be null")
        return self


class ProductUnitResponse(ProductUnitCreate):
    id: PositiveID
    product_id: PositiveID
    product_name: ProductName
    base_unit: UnitName
    base_stock_qty: StockQuantity
    product_is_active: bool

    @computed_field
    @property
    def available_quantity(self) -> int:
        """Advisory quantity in this unit, not a stock reservation."""
        if not self.is_active or not self.product_is_active:
            return 0
        return self.base_stock_qty // self.conversion_factor


class ProductUnitLookup(BaseSchema):
    sku: SKU | None = None
    barcode: Barcode | None = None

    @model_validator(mode="after")
    def require_one_identifier(self):
        if (self.sku is None) == (self.barcode is None):
            raise ValueError("Provide exactly one of sku or barcode")
        return self
