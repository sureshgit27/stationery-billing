import unittest

from uuid import uuid4

from mysql.connector import IntegrityError

from app.database import (
    initialize_pool,
    get_db_connection,
    get_cursor,
    fetch_one,
    fetch_all,
    execute_query,
    transaction,
    QueryResult,
)


class TestDatabase(unittest.TestCase):

    @classmethod
    def setUpClass(cls):

        initialize_pool()

    def setUp(self):

        self.db_dependency = get_db_connection()

        self.connection = next(
            self.db_dependency
        )

        self.addCleanup(
            self.db_dependency.close
        )

        self.test_name = (
            f"TEST-{uuid4().hex}"
        )

    # Test 1
    def test_database_connection(self):

        self.assertTrue(
            self.connection.is_connected()
        )

    # Test 2
    def test_dictionary_cursor(self):

        with get_cursor(self.connection) as cursor:

            cursor.execute(
                "SELECT 1 AS test_value"
            )

            result = cursor.fetchone()

            self.assertEqual(
                result["test_value"],
                1,
            )

    # Test 3
    def test_fetch_one(self):

        product = fetch_one(
            self.connection,
            """
            SELECT sku, name
            FROM products
            WHERE sku = %s
            """,
            ("PEN-001",),
        )

        self.assertIsNotNone(product)

        self.assertEqual(
            product["sku"],
            "PEN-001",
        )

    # Test 4
    def test_fetch_one_not_found(self):

        result = fetch_one(
            self.connection,
            """
            SELECT id
            FROM products
            WHERE sku = %s
            """,
            (self.test_name,),
        )

        self.assertIsNone(result)

    # Test 5
    def test_fetch_all(self):

        categories = fetch_all(
            self.connection,
            """
            SELECT id, name
            FROM categories
            ORDER BY id
            """,
        )

        self.assertIsInstance(
            categories,
            list,
        )

        self.assertGreaterEqual(
            len(categories),
            5,
        )

    # Test 6
    def test_fetch_all_empty(self):

        products = fetch_all(
            self.connection,
            """
            SELECT id
            FROM products
            WHERE sku = %s
            """,
            (self.test_name,),
        )

        self.assertEqual(products, [])

    # Test 7
    def test_multiple_parameters(self):

        product = fetch_one(
            self.connection,
            """
            SELECT sku, brand
            FROM products
            WHERE sku = %s
            AND brand = %s
            """,
            ("PEN-001", "Reynolds"),
        )

        self.assertIsNotNone(product)

        self.assertEqual(
            product["brand"],
            "Reynolds",
        )

    # Test 8
    def test_parameterized_query(self):

        result = fetch_one(
            self.connection,
            "SELECT %s AS test_value",
            ("O'Reilly",),
        )

        self.assertEqual(
            result["test_value"],
            "O'Reilly",
        )

    # Test 9
    def test_execute_query(self):

        self.connection.start_transaction()

        try:

            result = execute_query(
                self.connection,
                """
                INSERT INTO categories (name)
                VALUES (%s)
                """,
                (self.test_name,),
            )

            self.assertIsInstance(
                result,
                QueryResult,
            )

            self.assertEqual(
                result.rowcount,
                1,
            )

            self.assertIsNotNone(
                result.lastrowid
            )

        finally:

            self.connection.rollback()

    # Test 10
    def test_transaction_commit(self):

        try:

            with transaction(self.connection):

                execute_query(
                    self.connection,
                    """
                    INSERT INTO categories (name)
                    VALUES (%s)
                    """,
                    (self.test_name,),
                )

            # Verify using a separate connection.
            verifier = get_db_connection()

            try:

                verify_connection = next(
                    verifier
                )

                category = fetch_one(
                    verify_connection,
                    """
                    SELECT id, name
                    FROM categories
                    WHERE name = %s
                    """,
                    (self.test_name,),
                )

                self.assertIsNotNone(
                    category
                )

            finally:

                verifier.close()

        finally:

            # Remove committed test data.
            self.connection.rollback()

            with transaction(self.connection):

                execute_query(
                    self.connection,
                    """
                    DELETE FROM categories
                    WHERE name = %s
                    """,
                    (self.test_name,),
                )

    # Test 11
    def test_transaction_rollback(self):

        with self.assertRaises(ValueError):

            with transaction(self.connection):

                execute_query(
                    self.connection,
                    """
                    INSERT INTO categories (name)
                    VALUES (%s)
                    """,
                    (self.test_name,),
                )

                raise ValueError(
                    "Simulated failure"
                )

        category = fetch_one(
            self.connection,
            """
            SELECT id
            FROM categories
            WHERE name = %s
            """,
            (self.test_name,),
        )

        self.assertIsNone(category)

    # Test 12
    def test_duplicate_category_rollback(self):

        with self.assertRaises(IntegrityError):

            with transaction(self.connection):

                execute_query(
                    self.connection,
                    """
                    INSERT INTO categories (name)
                    VALUES (%s)
                    """,
                    (self.test_name,),
                )

                execute_query(
                    self.connection,
                    """
                    INSERT INTO categories (name)
                    VALUES (%s)
                    """,
                    (self.test_name,),
                )

        category = fetch_one(
            self.connection,
            """
            SELECT id
            FROM categories
            WHERE name = %s
            """,
            (self.test_name,),
        )

        self.assertIsNone(category)

    # Test 13
    def test_nested_transaction_rejected(self):

        with transaction(self.connection):

            with self.assertRaises(RuntimeError):

                with transaction(self.connection):
                    pass

    # Test 14
    def test_connection_reusable_after_error(self):

        with self.assertRaises(ValueError):

            with get_cursor(self.connection):

                raise ValueError(
                    "Simulated cursor error"
                )

        result = fetch_one(
            self.connection,
            "SELECT 1 AS test_value",
        )

        self.assertEqual(
            result["test_value"],
            1,
        )


if __name__ == "__main__":

    unittest.main()