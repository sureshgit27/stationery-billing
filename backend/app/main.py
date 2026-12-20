import logging
from contextlib import asynccontextmanager

from fastapi import Depends, FastAPI, HTTPException, Request
from fastapi.exceptions import RequestValidationError
from fastapi.exception_handlers import request_validation_exception_handler
from fastapi.responses import JSONResponse
from fastapi.middleware.cors import CORSMiddleware
from mysql.connector import Error
from mysql.connector.pooling import PooledMySQLConnection

from app.config import settings
from app.database import (
    initialize_pool,
    get_db_connection,
)


from app.security import validate_auth_configuration
from app.dependencies import require_admin, require_catalog_access, require_customer_access


logging.basicConfig(level=logging.INFO)

logger = logging.getLogger(__name__)


@asynccontextmanager
async def lifespan(app: FastAPI):
    validate_auth_configuration()
    initialize_pool()
    yield


app = FastAPI(
    title=settings.app_name,
    version=settings.app_version,
    description="Stationery Billing and Inventory Management API",
    lifespan=lifespan,
)


app.add_middleware(
    CORSMiddleware,
    allow_origins=[settings.frontend_origin],
    allow_credentials=False,
    allow_methods=["*"],
    allow_headers=["*"],
)


@app.get("/")
def home():
    return {
        "message": "Welcome to Stationery Billing API",
        "version": settings.app_version,
        "status": "running",
    }


@app.get("/api/health", dependencies=[Depends(require_admin)])
def health_check(
    connection: PooledMySQLConnection = Depends(
        get_db_connection
    ),
):
    cursor = None

    try:
        cursor = connection.cursor(dictionary=True)

        cursor.execute(
            "SELECT DATABASE() AS database_name, "
            "1 AS connection_test"
        )

        result = cursor.fetchone()

        return {
            "status": "healthy",
            "database": "connected",
            "database_name": result["database_name"],
            "pool_size": settings.db_pool_size,
        }

    except Error as exc:
        logger.exception("Database health check failed")

        raise HTTPException(
            status_code=503,
            detail="Database health check failed",
        ) from exc

    finally:
        if cursor is not None:
            cursor.close()


from app.routers import categories, products, product_units, customers, auth, users, billing, inventory, returns, reports

# ----------------------------------------
# Register API routers
# ----------------------------------------

app.include_router(categories.router, dependencies=[Depends(require_catalog_access)])
app.include_router(products.router, dependencies=[Depends(require_catalog_access)])
app.include_router(product_units.router, dependencies=[Depends(require_catalog_access)])
app.include_router(customers.router, dependencies=[Depends(require_customer_access)])
app.include_router(auth.router)
app.include_router(users.router)
app.include_router(billing.router)
app.include_router(inventory.router)
app.include_router(returns.router)
app.include_router(reports.router)


@app.exception_handler(RequestValidationError)
async def safe_request_validation(request: Request, exc: RequestValidationError):
    # Do not echo submitted passwords or the raw request body in 422 responses.
    if request.url.path.startswith(("/api/auth", "/api/users")):
        errors = [
            {key: error[key] for key in ("loc", "msg", "type") if key in error}
            for error in exc.errors()
        ]
        return JSONResponse(status_code=422, content={"detail": errors})
    return await request_validation_exception_handler(request, exc)
