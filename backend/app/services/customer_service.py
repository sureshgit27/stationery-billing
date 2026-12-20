"""Atomic customer management. Invoice snapshots and foreign keys stay intact."""
from mysql.connector.pooling import PooledMySQLConnection

from app import customer_crud as customers
from app.customer_schemas import CustomerCreate, CustomerResponse, CustomerUpdate, validate_state_match
from app.database import transaction


class CustomerNotFoundError(Exception):
    pass


class CustomerValidationError(Exception):
    pass


def _lock(connection, customer_id):
    customer = customers.lock_customer(connection, customer_id)
    if customer is None:
        raise CustomerNotFoundError("Customer not found")
    return customer


def _response(connection, customer_id):
    row = customers.read_customer(connection, customer_id)
    if row is None:
        raise RuntimeError("Saved customer could not be retrieved")
    return CustomerResponse.model_validate(row)


def create_customer(connection: PooledMySQLConnection,
                    customer: CustomerCreate) -> CustomerResponse:
    with transaction(connection):
        customer_id = customers.insert_customer(connection, customer)
        return _response(connection, customer_id)


def update_customer(connection: PooledMySQLConnection, customer_id: int,
                    customer: CustomerUpdate) -> CustomerResponse:
    changes = customer.model_dump(exclude_unset=True)
    with transaction(connection):
        current = _lock(connection, customer_id)
        if "gstin" in changes or "state_code" in changes:
            try:
                validate_state_match(
                    changes.get("gstin", current["gstin"]),
                    changes.get("state_code", current["state_code"]),
                )
            except ValueError as exc:
                raise CustomerValidationError(str(exc)) from exc
        customers.update_customer(connection, customer_id, changes)
        return _response(connection, customer_id)


def deactivate_customer(connection: PooledMySQLConnection, customer_id: int) -> None:
    """Idempotent soft deletion, including customers already used by invoices."""
    with transaction(connection):
        current = _lock(connection, customer_id)
        if current["is_active"]:
            customers.deactivate_customer(connection, customer_id)
