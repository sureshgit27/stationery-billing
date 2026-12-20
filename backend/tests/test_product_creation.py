
import unittest

from datetime import datetime
from unittest.mock import MagicMock, patch

from mysql.connector import Error, errorcode
from pydantic import ValidationError

from app.schemas import ProductCreate, ProductResponse

from app.services.inventory_service import (
    create_product,
    DuplicateProductError,
)


SERVICE = "app.services.inventory_service"


class TestAtomicProductCreation(unittest.TestCase):

    def setUp(self):

        self.connection = MagicMock()
        self.connection.in_transaction = False

        self.product = ProductCreate(
            sku="TEST-PEN-001",
            barcode=None,
            name="Test Pilot Blue Pen",
            category_id=2,
            brand="Pilot",
            unit="piece",
            cost_price="15.00",
            selling_price="25.00",
            tax_rate="18.00",
            stock_qty=100,
            low_stock_threshold=10,
        )

        self.saved_product = {
            **self.product.model_dump(),
            "id": 21,
            "category_name": "Pens & Pencils",
            "created_at": datetime.now(),
            "updated_at": datetime.now(),
            "is_low_stock": False,
        }


    # Test 1: Successful transaction
    @patch(f"{SERVICE}.get_product_by_id")
    @patch(f"{SERVICE}._create_opening_stock_movement")
    @patch(f"{SERVICE}._create_product_record")
    def test_successful_transaction(
        self,
        mock_create_record,
        mock_create_movement,
        mock_get_product,
    ):

        mock_create_record.return_value = 21
        mock_create_movement.return_value = 31
        mock_get_product.return_value = self.saved_product

        response = create_product(
            self.connection,
            self.product,
        )

        self.assertIsInstance(
            response,
            ProductResponse,
        )

        self.assertEqual(response.id, 21)
        self.assertEqual(response.stock_qty, 100)

        mock_create_record.assert_called_once_with(
            self.connection,
            self.product,
        )

        mock_create_movement.assert_called_once_with(
            self.connection,
            product_id=21,
            stock_qty=100,
            user_id=None,
        )

        mock_get_product.assert_called_once_with(
            self.connection,
            21,
        )

        self.connection.start_transaction.assert_called_once()
        self.connection.commit.assert_called_once()
        self.connection.rollback.assert_not_called()


    # Test 2: Opening stock movement failure
    @patch(f"{SERVICE}.get_product_by_id")
    @patch(f"{SERVICE}._create_opening_stock_movement")
    @patch(f"{SERVICE}._create_product_record")
    def test_movement_failure_rolls_back(
        self,
        mock_create_record,
        mock_create_movement,
        mock_get_product,
    ):

        mock_create_record.return_value = 21

        mock_create_movement.side_effect = RuntimeError(
            "Simulated movement failure"
        )

        with self.assertRaises(RuntimeError):

            create_product(
                self.connection,
                self.product,
            )

        mock_create_record.assert_called_once()
        mock_create_movement.assert_called_once()
        mock_get_product.assert_not_called()

        self.connection.rollback.assert_called_once()
        self.connection.commit.assert_not_called()


    # Test 3: Duplicate-key database error
    @patch(f"{SERVICE}._create_product_record")
    def test_duplicate_key_error(
        self,
        mock_create_record,
    ):

        database_error = Error(
            msg="Duplicate entry",
            errno=errorcode.ER_DUP_ENTRY,
        )

        mock_create_record.side_effect = database_error

        with self.assertRaises(
            DuplicateProductError
        ) as context:

            create_product(
                self.connection,
                self.product,
            )

        self.assertIs(
            context.exception.__cause__,
            database_error,
        )

        self.connection.rollback.assert_called_once()
        self.connection.commit.assert_not_called()


    # Test 4: Unexpected database error
    @patch(f"{SERVICE}._create_product_record")
    def test_unexpected_database_error(
        self,
        mock_create_record,
    ):

        database_error = Error(
            msg="Simulated connection failure",
            errno=2013,
        )

        mock_create_record.side_effect = database_error

        with self.assertRaises(Error) as context:

            create_product(
                self.connection,
                self.product,
            )

        self.assertIs(
            context.exception,
            database_error,
        )

        self.connection.rollback.assert_called_once()
        self.connection.commit.assert_not_called()


    # Test 5: Invalid response data
    @patch(f"{SERVICE}.get_product_by_id")
    @patch(f"{SERVICE}._create_opening_stock_movement")
    @patch(f"{SERVICE}._create_product_record")
    def test_invalid_response_rolls_back(
        self,
        mock_create_record,
        mock_create_movement,
        mock_get_product,
    ):

        mock_create_record.return_value = 21
        mock_create_movement.return_value = 31

        invalid_response = self.saved_product.copy()
        del invalid_response["category_name"]

        mock_get_product.return_value = invalid_response

        with self.assertRaises(ValidationError):

            create_product(
                self.connection,
                self.product,
            )

        self.connection.rollback.assert_called_once()
        self.connection.commit.assert_not_called()


if __name__ == "__main__":
    unittest.main()


