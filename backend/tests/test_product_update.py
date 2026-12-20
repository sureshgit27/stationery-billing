
import unittest

from datetime import datetime
from decimal import Decimal
from unittest.mock import MagicMock, patch

from mysql.connector import IntegrityError
from pydantic import ValidationError

from app.database import QueryResult

from app.schemas import (
    ProductUpdate,
    ProductResponse,
)

from app.crud import (
    PRODUCT_UPDATE_COLUMNS,
    build_product_update_query,
)

from app.services.inventory_service import (
    update_product,
    validate_category_change,
    validate_product_identifier_changes,
    validate_base_unit_change,
    ProductNotFoundError,
    DuplicateProductError,
    DuplicateSKUError,
    DuplicateBarcodeError,
    BaseUnitChangeError,
)


SERVICE = "app.services.inventory_service"


# ==========================================
# REUSABLE PRODUCT TEST DATA
# ==========================================

def make_product(**overrides):

    product = {
        "id": 1,
        "sku": "TEST-PEN-001",
        "barcode": "123456789",
        "name": "Test Pen",
        "category_id": 1,
        "category_name": "Pens & Pencils",
        "brand": "Test Brand",
        "unit": "piece",
        "hsn_code": "9608",
        "cost_price": Decimal("5.00"),
        "selling_price": Decimal("10.00"),
        "tax_rate": Decimal("18.00"),
        "stock_qty": 20,
        "low_stock_threshold": 10,
        "is_active": True,
        "is_low_stock": False,
        "created_at": datetime(2026, 1, 1),
        "updated_at": datetime(2026, 1, 1),
    }

    product.update(overrides)

    return product


# ==========================================
# GROUP 1: SCHEMA VALIDATION
# ==========================================

class TestProductUpdateSchema(unittest.TestCase):

    # TEST 1

    def test_partial_update(self):

        product = ProductUpdate(
            selling_price="12.50"
        )

        self.assertEqual(
            product.model_dump(
                exclude_unset=True
            ),
            {
                "selling_price": Decimal("12.50")
            },
        )

    # TEST 2

    def test_empty_update_rejected(self):

        with self.assertRaises(ValidationError):

            ProductUpdate()

    # TEST 3

    def test_nullable_fields_preserved(self):

        product = ProductUpdate(
            barcode=None,
            brand=None,
            hsn_code=None,
        )

        self.assertEqual(
            product.model_dump(
                exclude_unset=True
            ),
            {
                "barcode": None,
                "brand": None,
                "hsn_code": None,
            },
        )

    # TEST 4

    def test_required_field_cannot_be_null(self):

        with self.assertRaises(ValidationError):

            ProductUpdate(name=None)

    # TEST 5

    def test_zero_and_false_preserved(self):

        product = ProductUpdate(
            selling_price="0.00",
            low_stock_threshold=0,
            is_active=False,
        )

        updates = product.model_dump(
            exclude_unset=True
        )

        self.assertEqual(
            updates["selling_price"],
            Decimal("0.00"),
        )

        self.assertEqual(
            updates["low_stock_threshold"],
            0,
        )

        self.assertIs(
            updates["is_active"],
            False,
        )

    # TEST 6

    def test_invalid_and_protected_fields(self):

        invalid_cases = [
            {"stock_qty": 100},
            {"id": 5},
            {"selling_price": "-10.00"},
            {"cost_price": "-5.00"},
            {"tax_rate": "101.00"},
            {"sku": "   "},
            {"category_id": 0},
        ]

        for fields in invalid_cases:

            with self.subTest(fields=fields):

                with self.assertRaises(
                    ValidationError
                ):

                    ProductUpdate(**fields)


# ==========================================
# GROUP 2: DYNAMIC SQL GENERATION
# ==========================================

class TestProductUpdateSQL(unittest.TestCase):

    # TEST 7

    def test_single_field_query(self):

        query, params = build_product_update_query(
            1,
            {"name": "Updated Pen"},
        )

        self.assertEqual(
            query,
            "UPDATE products SET name = %s WHERE id = %s",
        )

        self.assertEqual(
            params,
            ("Updated Pen", 1),
        )

    # TEST 8

    def test_multiple_field_query(self):

        query, params = build_product_update_query(
            5,
            {
                "name": "Premium Pen",
                "selling_price": Decimal("25.00"),
            },
        )

        self.assertEqual(
            query,
            "UPDATE products SET name = %s, "
            "selling_price = %s WHERE id = %s",
        )

        self.assertEqual(
            params,
            (
                "Premium Pen",
                Decimal("25.00"),
                5,
            ),
        )

    # TEST 9

    def test_nullable_and_false_values(self):

        query, params = build_product_update_query(
            1,
            {
                "barcode": None,
                "is_active": False,
            },
        )

        self.assertEqual(
            query,
            "UPDATE products SET barcode = %s, "
            "is_active = %s WHERE id = %s",
        )

        self.assertEqual(
            params,
            (None, False, 1),
        )

    # TEST 10

    def test_empty_update_query_rejected(self):

        with self.assertRaises(ValueError):

            build_product_update_query(
                1,
                {},
            )

    # TEST 11

    def test_protected_columns_rejected(self):

        invalid_columns = [
            "stock_qty",
            "id",
            "created_at",
            "updated_at",
            "name = NULL",
        ]

        for column in invalid_columns:

            with self.subTest(column=column):

                self.assertNotIn(
                    column,
                    PRODUCT_UPDATE_COLUMNS,
                )

                with self.assertRaises(ValueError):

                    build_product_update_query(
                        1,
                        {column: 100},
                    )

    # TEST 12

    def test_user_values_are_parameterized(self):

        name = "Customer's Premium Pen"

        query, params = build_product_update_query(
            1,
            {"name": name},
        )

        self.assertNotIn(
            name,
            query,
        )

        self.assertEqual(
            params,
            (name, 1),
        )

        self.assertEqual(
            query.count("%s"),
            2,
        )


# ==========================================
# GROUP 3: BUSINESS VALIDATION HELPERS
# ==========================================

class TestProductUpdateValidation(unittest.TestCase):

    def setUp(self):

        self.connection = MagicMock()

        self.connection.in_transaction = True

        self.product = make_product()

    # TEST 13

    def test_category_omitted_or_unchanged(self):

        with patch(
            f"{SERVICE}.validate_category"
        ) as mocked_validate:

            validate_category_change(
                self.connection,
                self.product,
                {"name": "Updated Pen"},
            )

            validate_category_change(
                self.connection,
                self.product,
                {"category_id": 1},
            )

            mocked_validate.assert_not_called()

    # TEST 14

    def test_changed_category_validated(self):

        with patch(
            f"{SERVICE}.validate_category"
        ) as mocked_validate:

            validate_category_change(
                self.connection,
                self.product,
                {"category_id": 2},
            )

            mocked_validate.assert_called_once_with(
                self.connection,
                2,
            )

    # TEST 15

    def test_duplicate_sku_rejected(self):

        with patch(
            f"{SERVICE}.get_product_by_sku",
            return_value={
                "id": 2,
                "sku": "EXISTING-SKU",
            },
        ):

            with self.assertRaises(
                DuplicateSKUError
            ):

                validate_product_identifier_changes(
                    self.connection,
                    self.product,
                    {"sku": "EXISTING-SKU"},
                )

    # TEST 16

    def test_duplicate_barcode_rejected(self):

        with patch(
            f"{SERVICE}.get_product_by_barcode",
            return_value={
                "id": 2,
                "barcode": "987654321",
            },
        ):

            with self.assertRaises(
                DuplicateBarcodeError
            ):

                validate_product_identifier_changes(
                    self.connection,
                    self.product,
                    {"barcode": "987654321"},
                )

    # TEST 17

    def test_barcode_can_be_cleared(self):

        with patch(
            f"{SERVICE}.get_product_by_barcode"
        ) as mocked_lookup:

            validate_product_identifier_changes(
                self.connection,
                self.product,
                {"barcode": None},
            )

            mocked_lookup.assert_not_called()

    # TEST 18

    def test_base_unit_protection(self):

        with patch(
            f"{SERVICE}.get_product_inventory_dependencies"
        ) as mocked_dependencies:

            # Positive stock: reject immediately

            with self.assertRaises(
                BaseUnitChangeError
            ):

                validate_base_unit_change(
                    self.connection,
                    self.product,
                    {"unit": "box"},
                )

            mocked_dependencies.assert_not_called()

            # Zero stock but existing history:
            # reject each dependency separately

            zero_stock_product = make_product(
                stock_qty=0
            )

            dependency_names = [
                "has_stock_movements",
                "has_product_units",
                "has_invoice_items",
            ]

            for dependency in dependency_names:

                with self.subTest(
                    dependency=dependency
                ):

                    dependencies = {
                        name: name == dependency
                        for name in dependency_names
                    }

                    mocked_dependencies.return_value = (
                        dependencies
                    )

                    with self.assertRaises(
                        BaseUnitChangeError
                    ):

                        validate_base_unit_change(
                            self.connection,
                            zero_stock_product,
                            {"unit": "box"},
                        )

            # Zero stock and no history:
            # allow the change

            mocked_dependencies.return_value = {
                "has_stock_movements": False,
                "has_product_units": False,
                "has_invoice_items": False,
            }

            validate_base_unit_change(
                self.connection,
                zero_stock_product,
                {"unit": "box"},
            )


# ==========================================
# GROUP 4: ATOMIC PRODUCT UPDATE SERVICE
# ==========================================

class TestAtomicProductUpdate(unittest.TestCase):

    def setUp(self):

        self.connection = MagicMock()

        self.connection.in_transaction = False

        self.product = make_product()

        # Simulate transaction state changes.
        # The actual transaction helper still runs.

        def start_transaction(*args, **kwargs):

            self.connection.in_transaction = True

        def finish_transaction():

            self.connection.in_transaction = False

        self.connection.start_transaction.side_effect = (
            start_transaction
        )

        self.connection.commit.side_effect = (
            finish_transaction
        )

        self.connection.rollback.side_effect = (
            finish_transaction
        )

        # Patch only the service dependencies.

        self.mock_lock = self.start_patch(
            "lock_product_by_id",
            return_value=self.product,
        )

        self.mock_category = self.start_patch(
            "validate_category_change"
        )

        self.mock_identifiers = self.start_patch(
            "validate_product_identifier_changes"
        )

        self.mock_unit = self.start_patch(
            "validate_base_unit_change"
        )

        self.mock_update = self.start_patch(
            "update_product_record",
            return_value=QueryResult(
                rowcount=1,
                lastrowid=None,
            ),
        )

        self.mock_read = self.start_patch(
            "get_product_by_id",
            return_value=make_product(
                selling_price=Decimal("12.00")
            ),
        )

    def start_patch(self, name, **kwargs):

        patcher = patch(
            f"{SERVICE}.{name}",
            **kwargs,
        )

        mocked_function = patcher.start()

        self.addCleanup(patcher.stop)

        return mocked_function

    # TEST 19

    def test_successful_update_commits(self):

        result = update_product(
            self.connection,
            1,
            ProductUpdate(
                selling_price="12.00"
            ),
        )

        self.assertIsInstance(
            result,
            ProductResponse,
        )

        self.assertEqual(
            result.selling_price,
            Decimal("12.00"),
        )

        self.mock_lock.assert_called_once_with(
            self.connection,
            1,
        )

        self.mock_update.assert_called_once_with(
            self.connection,
            1,
            {
                "selling_price": Decimal("12.00")
            },
        )

        self.mock_read.assert_called_once_with(
            self.connection,
            1,
        )

        self.mock_category.assert_called_once()

        self.mock_identifiers.assert_called_once()

        self.mock_unit.assert_called_once()

        self.connection.commit.assert_called_once()

        self.connection.rollback.assert_not_called()

        self.assertFalse(
            self.connection.in_transaction
        )

    # TEST 20

    def test_missing_product_rolls_back(self):

        self.mock_lock.return_value = None

        with self.assertRaises(
            ProductNotFoundError
        ):

            update_product(
                self.connection,
                999,
                ProductUpdate(
                    name="Missing Product"
                ),
            )

        self.mock_update.assert_not_called()

        self.connection.commit.assert_not_called()

        self.connection.rollback.assert_called_once()

    # TEST 21

    def test_unchanged_values_are_valid(self):

        self.mock_update.return_value = QueryResult(
            rowcount=0,
            lastrowid=None,
        )

        self.mock_read.return_value = self.product

        result = update_product(
            self.connection,
            1,
            ProductUpdate(
                selling_price="10.00"
            ),
        )

        self.assertEqual(
            result.selling_price,
            Decimal("10.00"),
        )

        self.connection.commit.assert_called_once()

        self.connection.rollback.assert_not_called()

    # TEST 22

    def test_unexpected_failure_rolls_back(self):

        self.mock_read.side_effect = RuntimeError(
            "Simulated response retrieval failure"
        )

        with self.assertRaises(RuntimeError):

            update_product(
                self.connection,
                1,
                ProductUpdate(
                    selling_price="12.00"
                ),
            )

        self.mock_update.assert_called_once()

        self.connection.commit.assert_not_called()

        self.connection.rollback.assert_called_once()

        self.assertFalse(
            self.connection.in_transaction
        )

    # TEST 23

    def test_invalid_response_rolls_back(self):

        self.mock_read.return_value = make_product(
            stock_qty=-1
        )

        with self.assertRaises(ValidationError):

            update_product(
                self.connection,
                1,
                ProductUpdate(
                    selling_price="12.00"
                ),
            )

        self.mock_update.assert_called_once()

        self.connection.commit.assert_not_called()

        self.connection.rollback.assert_called_once()

    # TEST 24

    def test_duplicate_database_error_translated(self):

        database_error = IntegrityError(
            msg="Duplicate entry",
            errno=1062,
        )

        self.mock_update.side_effect = (
            database_error
        )

        with self.assertRaises(
            DuplicateProductError
        ) as context:

            update_product(
                self.connection,
                1,
                ProductUpdate(
                    sku="DUPLICATE-SKU"
                ),
            )

        self.assertIs(
            context.exception.__cause__,
            database_error,
        )

        self.connection.commit.assert_not_called()

        self.connection.rollback.assert_called_once()


if __name__ == "__main__":

    unittest.main(verbosity=2)
