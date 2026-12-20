"""Customer management API; invoice history is preserved by soft deactivation."""
import logging
from contextlib import contextmanager
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Path, Query, Response
from mysql.connector import Error
from mysql.connector.pooling import PooledMySQLConnection
from pydantic import ValidationError

from app import customer_crud as customers
from app.customer_schemas import (
    CustomerCreate, CustomerListResponse, CustomerQueryParams, CustomerResponse, CustomerUpdate,
)
from app.database import get_db_connection
from app.services import customer_service as service

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/api/customers", tags=["Customers"])
DatabaseConnection = Annotated[PooledMySQLConnection, Depends(get_db_connection)]
CustomerID = Annotated[int, Path(gt=0, le=18446744073709551615)]


@contextmanager
def translate_customer_errors():
    try:
        yield
    except service.CustomerNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except service.CustomerValidationError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    except Error as exc:
        if exc.errno in {1040, 1205, 1213, 2002, 2003, 2006, 2013, 2055}:
            logger.exception("Temporary customer database error")
            raise HTTPException(status_code=503, detail="Database temporarily unavailable") from exc
        logger.exception("Unexpected customer database error")
        raise HTTPException(status_code=500, detail="An unexpected database error occurred") from exc
    except (RuntimeError, ValidationError) as exc:
        logger.exception("Unexpected customer service error")
        raise HTTPException(status_code=500, detail="An unexpected customer error occurred") from exc


@router.get("", response_model=CustomerListResponse)
def list_customers(params: Annotated[CustomerQueryParams, Query()],
                   connection: DatabaseConnection):
    """Active customers by default; search name, phone, or GSTIN."""
    with translate_customer_errors():
        if connection.in_transaction:
            raise RuntimeError("Customer listing requires a fresh connection")
        connection.start_transaction(isolation_level="REPEATABLE READ", readonly=True)
        try:
            return customers.list_customers(connection, params)
        finally:
            connection.rollback()


@router.get("/{customer_id}", response_model=CustomerResponse)
def read_customer(customer_id: CustomerID, connection: DatabaseConnection):
    """Read an active or inactive customer profile."""
    with translate_customer_errors():
        customer = customers.read_customer(connection, customer_id)
        if customer is None:
            raise HTTPException(status_code=404, detail="Customer not found")
        return CustomerResponse.model_validate(customer)


@router.post("", response_model=CustomerResponse, status_code=201)
def add_customer(customer: CustomerCreate, connection: DatabaseConnection):
    with translate_customer_errors():
        return service.create_customer(connection, customer)


@router.put("/{customer_id}", response_model=CustomerResponse)
def edit_customer(customer_id: CustomerID, customer: CustomerUpdate,
                  connection: DatabaseConnection):
    with translate_customer_errors():
        return service.update_customer(connection, customer_id, customer)


@router.delete("/{customer_id}", status_code=204, response_class=Response)
def remove_customer(customer_id: CustomerID, connection: DatabaseConnection):
    """Deactivate rather than remove a customer's invoice relationship."""
    with translate_customer_errors():
        service.deactivate_customer(connection, customer_id)
    return Response(status_code=204)
