import unittest
from unittest.mock import patch

from uuid import uuid4

from fastapi.testclient import TestClient

from app.main import app
from app.dependencies import get_current_user
from app.auth_schemas import UserResponse

from app.database import (
    get_db_connection,
    execute_query,
    transaction,
)


class TestCategories(unittest.TestCase):

    @classmethod
    def setUpClass(cls):

        # The existing category integration suite tests category business logic.
        # New authentication tests exercise the real authorization dependency.
        cls.enterClassContext(patch("app.main.validate_auth_configuration"))
        overrides = app.dependency_overrides.copy()
        cls.addClassCleanup(app.dependency_overrides.update, overrides)
        cls.addClassCleanup(app.dependency_overrides.clear)
        app.dependency_overrides[get_current_user] = lambda: UserResponse(
            id=1, username="test-admin", role="admin", is_active=True, created_at=None
        )
        cls.client_context = TestClient(app)

        cls.client = cls.client_context.__enter__()

        cls.addClassCleanup(
            cls.client_context.__exit__,
            None,
            None,
            None,
        )

    def setUp(self):

        self.category_name = f"TEST-{uuid4().hex}"

        self.updated_name = f"UPDATED-{uuid4().hex}"

        self.created_ids = []

        self.addCleanup(self.cleanup_categories)

    def cleanup_categories(self):

        dependency = get_db_connection()

        try:

            connection = next(dependency)

            with transaction(connection):

                for category_id in self.created_ids:

                    execute_query(
                        connection,
                        """
                        DELETE FROM categories
                        WHERE id = %s
                        """,
                        (category_id,),
                    )

        finally:

            dependency.close()

    def create_test_category(self):

        response = self.client.post(
            "/api/categories",
            json={
                "name": self.category_name
            },
        )

        self.assertEqual(
            response.status_code,
            201,
            response.text,
        )

        category = response.json()

        self.created_ids.append(
            category["id"]
        )

        return category

    # Test 1
    def test_list_categories(self):

        response = self.client.get(
            "/api/categories"
        )

        self.assertEqual(
            response.status_code,
            200,
        )

        self.assertIsInstance(
            response.json(),
            list,
        )

        self.assertGreaterEqual(
            len(response.json()),
            5,
        )

    # Test 2
    def test_get_existing_category(self):

        category = self.create_test_category()

        response = self.client.get(
            f"/api/categories/{category['id']}"
        )

        self.assertEqual(
            response.status_code,
            200,
        )

        self.assertEqual(
            response.json()["name"],
            self.category_name,
        )

    # Test 3
    def test_category_not_found(self):

        response = self.client.get(
            "/api/categories/999999999999"
        )

        self.assertEqual(
            response.status_code,
            404,
        )

    # Test 4
    def test_create_category(self):

        category = self.create_test_category()

        self.assertEqual(
            category["name"],
            self.category_name,
        )

        self.assertIn("id", category)

        self.assertIn("created_at", category)

    # Test 5
    def test_duplicate_category(self):

        self.create_test_category()

        response = self.client.post(
            "/api/categories",
            json={
                "name": self.category_name
            },
        )

        self.assertEqual(
            response.status_code,
            409,
        )

    # Test 6
    def test_empty_category_name(self):

        response = self.client.post(
            "/api/categories",
            json={"name": ""},
        )

        self.assertEqual(
            response.status_code,
            422,
        )

    # Test 7
    def test_whitespace_category_name(self):

        response = self.client.post(
            "/api/categories",
            json={"name": "    "},
        )

        self.assertEqual(
            response.status_code,
            422,
        )

    # Test 8
    def test_update_category(self):

        category = self.create_test_category()

        response = self.client.put(
            f"/api/categories/{category['id']}",
            json={
                "name": self.updated_name
            },
        )

        self.assertEqual(
            response.status_code,
            200,
        )

        self.assertEqual(
            response.json()["name"],
            self.updated_name,
        )

    # Test 9
    def test_update_unchanged_name(self):

        category = self.create_test_category()

        response = self.client.put(
            f"/api/categories/{category['id']}",
            json={
                "name": self.category_name
            },
        )

        self.assertEqual(
            response.status_code,
            200,
        )

    # Test 10
    def test_update_duplicate_name(self):

        category = self.create_test_category()

        response = self.client.put(
            f"/api/categories/{category['id']}",
            json={
                "name": "Pens & Pencils"
            },
        )

        self.assertEqual(
            response.status_code,
            409,
        )

        verify = self.client.get(
            f"/api/categories/{category['id']}"
        )

        self.assertEqual(
            verify.status_code,
            200,
        )

        self.assertEqual(
            verify.json()["name"],
            self.category_name,
        )

    # Test 11
    def test_update_nonexistent_category(self):

        response = self.client.put(
            "/api/categories/999999999999",
            json={
                "name": self.updated_name
            },
        )

        self.assertEqual(
            response.status_code,
            404,
        )

    # Test 12
    def test_delete_category_with_products(self):

        response = self.client.delete(
            "/api/categories/2"
        )

        self.assertEqual(
            response.status_code,
            409,
        )

        verify = self.client.get(
            "/api/categories/2"
        )

        self.assertEqual(
            verify.status_code,
            200,
        )

    # Test 13
    def test_delete_unused_category(self):

        category = self.create_test_category()

        response = self.client.delete(
            f"/api/categories/{category['id']}"
        )

        self.assertEqual(
            response.status_code,
            204,
        )

        self.assertEqual(
            response.content,
            b"",
        )

        verify = self.client.get(
            f"/api/categories/{category['id']}"
        )

        self.assertEqual(
            verify.status_code,
            404,
        )

    # Test 14
    def test_delete_nonexistent_category(self):

        response = self.client.delete(
            "/api/categories/999999999999"
        )

        self.assertEqual(
            response.status_code,
            404,
        )

    # Test 15
    def test_invalid_category_id(self):

        response = self.client.get(
            "/api/categories/0"
        )

        self.assertEqual(
            response.status_code,
            422,
        )


if __name__ == "__main__":

    unittest.main()