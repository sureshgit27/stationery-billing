"""Administrator reports and dashboard, read-only."""
from contextlib import contextmanager
import logging
from typing import Annotated
from fastapi import APIRouter,HTTPException,Query
from mysql.connector import Error
from pydantic import ValidationError
from app.dependencies import AdminUser,DatabaseConnection
from app.report_schemas import (
    ReportPeriod,TopProductQuery,ReceivableQuery,SalesReport,DailyReport,TopProductReport,
    PaymentsReport,ReceivableReport,DashboardReport,
)
from app.services import report_service as service

router=APIRouter(prefix="/api/reports",tags=["Reports & Dashboard"])
logger=logging.getLogger(__name__)


@contextmanager
def translate():
    try:
        yield
    except Error as exc:
        logger.error("Reporting query failure: %s",exc.errno)
        if exc.errno in {1040,1205,1213,2002,2003,2006,2013,2055}:
            raise HTTPException(503,detail="Reports temporarily unavailable") from exc
        raise HTTPException(500,detail="Report could not be generated") from exc
    except (RuntimeError,ValidationError):
        logger.exception("Reporting operation failed")
        raise HTTPException(500,detail="Report could not be generated") from None


@router.get("/sales",response_model=SalesReport)
def sales(params:Annotated[ReportPeriod,Query()],user:AdminUser,conn:DatabaseConnection):
    with translate():
        return service.sales(conn,params)


@router.get("/daily-sales",response_model=DailyReport)
def daily(params:Annotated[ReportPeriod,Query()],user:AdminUser,conn:DatabaseConnection):
    with translate():
        return service.daily(conn,params)


@router.get("/top-products",response_model=TopProductReport)
def top(params:Annotated[TopProductQuery,Query()],user:AdminUser,conn:DatabaseConnection):
    with translate():
        return service.top(conn,params)


@router.get("/payments",response_model=PaymentsReport)
def payments(params:Annotated[ReportPeriod,Query()],user:AdminUser,conn:DatabaseConnection):
    with translate():
        return service.payments(conn,params)


@router.get("/receivables",response_model=ReceivableReport)
def receivables(params:Annotated[ReceivableQuery,Query()],user:AdminUser,conn:DatabaseConnection):
    with translate():
        return service.receivables(conn,params)


@router.get("/dashboard",response_model=DashboardReport)
def dashboard(params:Annotated[ReportPeriod,Query()],user:AdminUser,conn:DatabaseConnection):
    with translate():
        return service.dashboard(conn,params)
