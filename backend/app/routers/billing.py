"""Protected point-of-sale endpoints."""
from contextlib import contextmanager
import logging
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, HTTPException, Query, Path
from mysql.connector import Error
from pydantic import ValidationError

from app import billing_crud
from app.billing_schemas import CartRequest, CatalogMatch, CheckoutRequest, InvoiceDetail, InvoiceList, InvoiceQuery, Quote
from app.dependencies import CurrentUser, DatabaseConnection
from app.services import billing_service as service
from app.utils.calculations import CalculationError

router = APIRouter(prefix="/api/billing", tags=["Billing & POS"])
logger = logging.getLogger(__name__)


@contextmanager
def translate():
    try:
        yield
    except service.BillingConfigurationError as exc:
        raise HTTPException(503, detail=str(exc)) from exc
    except service.BillingNotFound as exc:
        raise HTTPException(404, detail=str(exc)) from exc
    except service.BillingForbidden as exc:
        raise HTTPException(403, detail=str(exc)) from exc
    except service.BillingConflict as exc:
        raise HTTPException(409, detail=str(exc)) from exc
    except CalculationError as exc:
        raise HTTPException(422, detail=str(exc)) from exc
    except Error as exc:
        if exc.errno == 1062:
            raise HTTPException(409, detail="Checkout already exists or conflicted; retrieve by checkout ID before retrying") from exc
        if exc.errno in {1205, 1213, 1040, 2002, 2003, 2006, 2013, 2055}:
            raise HTTPException(503, detail="Database temporarily unavailable; check checkout ID before retrying") from exc
        logger.error("Billing database failure: %s", exc.errno)
        raise HTTPException(500, detail="Billing operation failed; check checkout ID before retrying") from exc
    except (RuntimeError, ValidationError):
        logger.exception("Billing service failure")
        raise HTTPException(500, detail="Billing operation failed; check checkout ID before retrying") from None


@router.get("/config")
def config(user: CurrentUser):
    with translate():
        mode, state = service.billing_config()
        return {"price_mode": mode, "shop_state_code": state, "currency": "INR"}


@router.get("/catalog", response_model=list[CatalogMatch])
def catalog(user: CurrentUser, conn: DatabaseConnection,
            query: Annotated[str, Query(min_length=1, max_length=200)],
            limit: Annotated[int, Query(ge=1, le=100)] = 30):
    with translate():
        if not query.strip():
            raise HTTPException(422, detail="Search cannot be blank")
        with service.read_snapshot(conn):
            return [CatalogMatch.model_validate(row) for row in billing_crud.search_catalog(conn, query.strip(), limit)]


@router.post("/quote", response_model=Quote)
def quote(cart: CartRequest, user: CurrentUser, conn: DatabaseConnection):
    with translate():
        return service.quote_cart(conn, cart)


@router.post("/checkout", response_model=InvoiceDetail, status_code=201)
def checkout(request: CheckoutRequest, user: CurrentUser, conn: DatabaseConnection):
    with translate():
        return service.checkout(conn, user, request)


@router.get("/invoices", response_model=InvoiceList)
def list_invoices(params: Annotated[InvoiceQuery, Query()], user: CurrentUser, conn: DatabaseConnection):
    with translate(), service.read_snapshot(conn):
        return billing_crud.list_invoices(conn, params)


@router.get("/invoices/by-checkout/{checkout_id}", response_model=InvoiceDetail)
def by_checkout(checkout_id: UUID, user: CurrentUser, conn: DatabaseConnection):
    with translate():
        return service.get_invoice_by_checkout(conn, checkout_id)


@router.get("/invoices/{invoice_id}", response_model=InvoiceDetail)
def detail(invoice_id: Annotated[int, Path(gt=0, le=18446744073709551615)],
           user: CurrentUser, conn: DatabaseConnection):
    with translate():
        return service.get_invoice(conn, invoice_id)
