"""Run exactly the reports, returns, inventory, billing, authentication and prior mocked regression tests."""
import argparse
import os
from pathlib import Path
import sys
import unittest


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--backend", type=Path, default=Path(__file__).resolve().parent)
    backend = parser.parse_args().backend.resolve()
    os.chdir(backend)
    sys.path.insert(0, str(backend))
    sys.path.insert(0, str(backend / "tests"))
    names = [
        "test_reports_api", "test_returns_api", "test_inventory_api", "test_billing_api", "test_auth_api", "test_customers_api", "test_product_units_api",
        "test_products_api", "test_product_creation", "test_product_update",
        "test_pagination_schemas", "test_schemas",
    ]
    suite = unittest.defaultTestLoader.loadTestsFromNames(names)
    if suite.countTestCases() != 326:
        raise RuntimeError(f"Expected 326 tests, found {suite.countTestCases()}")
    result = unittest.TextTestRunner(verbosity=2).run(suite)
    return 0 if result.wasSuccessful() else 1


if __name__ == "__main__":
    sys.exit(main())
