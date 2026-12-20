
import unittest

from pydantic import ValidationError

from app.schemas import (
    ProductQueryParams,
    ProductListResponse,
    ProductResponse,
)


class TestPaginationSchemas(unittest.TestCase):

    def test_default_query_params(self):
        params = ProductQueryParams()

        self.assertEqual(params.page, 1)
        self.assertEqual(params.page_size, 20)
        self.assertIsNone(params.category_id)
        self.assertTrue(params.is_active)

    def test_custom_query_params(self):
        params = ProductQueryParams(
            page=2,
            page_size=10,
            category_id=2,
            is_active=False,
        )

        self.assertEqual(params.page, 2)
        self.assertEqual(params.page_size, 10)
        self.assertEqual(params.category_id, 2)
        self.assertFalse(params.is_active)

    def test_first_page_offset(self):
        params = ProductQueryParams(
            page=1,
            page_size=20,
        )

        self.assertEqual(params.offset, 0)

    def test_custom_page_offset(self):
        params = ProductQueryParams(
            page=3,
            page_size=10,
        )

        self.assertEqual(params.offset, 20)

    def test_invalid_page(self):
        with self.assertRaises(ValidationError):
            ProductQueryParams(page=0)

    def test_negative_page(self):
        with self.assertRaises(ValidationError):
            ProductQueryParams(page=-1)

    def test_invalid_page_size(self):
        with self.assertRaises(ValidationError):
            ProductQueryParams(page_size=0)

    def test_maximum_page_size(self):
        params = ProductQueryParams(page_size=100)

        self.assertEqual(params.page_size, 100)

    def test_page_size_above_limit(self):
        with self.assertRaises(ValidationError):
            ProductQueryParams(page_size=101)

    def test_invalid_category_id(self):
        with self.assertRaises(ValidationError):
            ProductQueryParams(category_id=0)

    def test_empty_product_list(self):
        response = ProductListResponse(
            total=0,
            page=1,
            page_size=20,
            total_pages=0,
            has_next=False,
            has_previous=False,
            products=[],
        )

        self.assertEqual(response.total, 0)
        self.assertEqual(response.total_pages, 0)
        self.assertEqual(response.products, [])
        self.assertFalse(response.has_next)
        self.assertFalse(response.has_previous)

    def test_product_list_response(self):
        product = {
            "id": 1,
            "sku": "PEN-001",
            "name": "Reynolds Blue Ball Pen",
            "category_id": 2,
            "category_name": "Pens & Pencils",
            "brand": "Reynolds",
            "unit": "piece",
            "cost_price": "6.00",
            "selling_price": "10.00",
            "tax_rate": "18.00",
            "stock_qty": 100,
            "low_stock_threshold": 20,
            "is_active": True,
            "is_low_stock": False,
            "created_at": "2026-12-12T10:00:00",
            "updated_at": "2026-12-12T10:00:00",
        }

        response = ProductListResponse(
            total=1,
            page=1,
            page_size=20,
            total_pages=1,
            has_next=False,
            has_previous=False,
            products=[product],
        )

        self.assertEqual(response.total, 1)
        self.assertEqual(len(response.products), 1)
        self.assertIsInstance(
            response.products[0],
            ProductResponse,
        )
        self.assertEqual(
            response.products[0].sku,
            "PEN-001",
        )

    def test_invalid_nested_product(self):
        with self.assertRaises(ValidationError):
            ProductListResponse(
                total=1,
                page=1,
                page_size=20,
                total_pages=1,
                has_next=False,
                has_previous=False,
                products=[{"id": 1}],
            )

    def test_negative_total(self):
        with self.assertRaises(ValidationError):
            ProductListResponse(
                total=-1,
                page=1,
                page_size=20,
                total_pages=0,
                has_next=False,
                has_previous=False,
                products=[],
            )


if __name__ == "__main__":
    unittest.main()
