import unittest
from decimal import Decimal

from pydantic import ValidationError

from app.schemas import (
    CategoryCreate,
    ProductCreate,
    ProductUpdate,
    ProductResponse,
)


class TestSchemas(unittest.TestCase):

    def setUp(self):

        self.product_data = {
            "sku": "PEN-003",
            "name": "Reynolds Black Ball Pen",
            "category_id": 2,
            "brand": "Reynolds",
            "cost_price": "6.00",
            "selling_price": "10.00",
            "tax_rate": "18.00",
            "stock_qty": 100,
            "low_stock_threshold": 20,
        }

    # Test 1
    def test_valid_category(self):

        category = CategoryCreate(
            name="Pens & Pencils"
        )

        self.assertEqual(
            category.name,
            "Pens & Pencils",
        )

    # Test 2
    def test_empty_category(self):

        with self.assertRaises(ValidationError):
            CategoryCreate(name="   ")

    # Test 3
    def test_valid_product(self):

        product = ProductCreate(
            **self.product_data
        )

        self.assertEqual(
            product.selling_price,
            Decimal("10.00"),
        )

        self.assertEqual(product.stock_qty, 100)

    # Test 4
    def test_empty_product_name(self):

        self.product_data["name"] = "   "

        with self.assertRaises(ValidationError):
            ProductCreate(**self.product_data)

    # Test 5
    def test_negative_price(self):

        self.product_data["selling_price"] = "-10"

        with self.assertRaises(ValidationError):
            ProductCreate(**self.product_data)

    # Test 6
    def test_invalid_tax_rate(self):

        self.product_data["tax_rate"] = "110"

        with self.assertRaises(ValidationError):
            ProductCreate(**self.product_data)

    # Test 7
    def test_negative_stock(self):

        self.product_data["stock_qty"] = -5

        with self.assertRaises(ValidationError):
            ProductCreate(**self.product_data)

    # Test 8
    def test_fractional_stock(self):

        self.product_data["stock_qty"] = 2.5

        with self.assertRaises(ValidationError):
            ProductCreate(**self.product_data)

    # Test 9
    def test_invalid_category_id(self):

        self.product_data["category_id"] = 0

        with self.assertRaises(ValidationError):
            ProductCreate(**self.product_data)

    # Test 10
    def test_nan_price(self):

        self.product_data["selling_price"] = "NaN"

        with self.assertRaises(ValidationError):
            ProductCreate(**self.product_data)

    # Test 11
    def test_partial_update(self):

        product = ProductUpdate(
            selling_price="12.00"
        )

        self.assertEqual(
            product.model_dump(exclude_unset=True),
            {
                "selling_price": Decimal("12.00")
            },
        )

    # Test 12
    def test_empty_update(self):

        with self.assertRaises(ValidationError):
            ProductUpdate()

    # Test 13
    def test_null_required_field(self):

        with self.assertRaises(ValidationError):
            ProductUpdate(name=None)

    # Test 14
    def test_nullable_brand(self):

        product = ProductUpdate(brand=None)

        self.assertEqual(
            product.model_dump(exclude_unset=True),
            {"brand": None},
        )

    # Test 15
    def test_direct_stock_update_rejected(self):

        with self.assertRaises(ValidationError):
            ProductUpdate(stock_qty=500)

    # Test 16
    def test_invalid_decimal_places(self):

        self.product_data["selling_price"] = "10.256"

        with self.assertRaises(ValidationError):
            ProductCreate(**self.product_data)

    # Test 17
    def test_product_response(self):

        product = ProductResponse(
            **self.product_data,
            id=1,
            category_name="Pens & Pencils",
            created_at="2026-12-12T10:00:00",
            updated_at="2026-12-12T10:00:00",
            is_low_stock=False,
        )

        self.assertEqual(product.id, 1)
        self.assertFalse(product.is_low_stock)

    # Test 18
    def test_unexpected_field(self):

        self.product_data["unknown_field"] = "test"

        with self.assertRaises(ValidationError):
            ProductCreate(**self.product_data)


if __name__ == "__main__":
    unittest.main()