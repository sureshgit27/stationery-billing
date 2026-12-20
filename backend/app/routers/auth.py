"""Login and authenticated identity/password endpoints."""
import logging
from contextlib import contextmanager

from fastapi import APIRouter, HTTPException, Request, Response
from mysql.connector import Error
from pydantic import ValidationError

from app import security
from app.auth_schemas import ChangePassword, LoginRequest, TokenResponse, UserResponse
from app.dependencies import CurrentUser, DatabaseConnection
from app.services import auth_service

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/api/auth", tags=["Authentication"])


@contextmanager
def translate_auth_errors():
    try:
        yield
    except auth_service.InvalidCredentialsError as exc:
        raise HTTPException(status_code=401, detail=str(exc), headers={"WWW-Authenticate": "Bearer"}) from exc
    except auth_service.UserNotFoundError as exc:
        raise HTTPException(status_code=404, detail="User not found") from exc
    except auth_service.UserConflictError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    except auth_service.AdminRequiredError as exc:
        raise HTTPException(status_code=403, detail="Administrator access required") from exc
    except (security.SecurityBusyError, security.SecurityConfigurationError) as exc:
        raise HTTPException(status_code=503, detail="Authentication temporarily unavailable") from exc
    except Error as exc:
        if exc.errno == 1062:
            raise HTTPException(status_code=409, detail="Username already exists") from exc
        if exc.errno in {1040, 1205, 1213, 2002, 2003, 2006, 2013, 2055}:
            logger.warning("Temporary user database error (%s)", exc.errno)
            raise HTTPException(status_code=503, detail="Database temporarily unavailable") from exc
        # Do not log SQL errors/messages which may contain password hash values.
        logger.error("Unexpected user database error (%s)", exc.errno)
        raise HTTPException(status_code=500, detail="An unexpected database error occurred") from exc
    except (RuntimeError, ValidationError) as exc:
        logger.error("Unexpected authentication service failure: %s", type(exc).__name__)
        raise HTTPException(status_code=500, detail="An unexpected authentication error occurred") from exc


@router.post("/login", response_model=TokenResponse)
def login(model: LoginRequest, request: Request, response: Response, connection: DatabaseConnection):
    ip = request.client.host if request.client else "unknown"
    if not security.login_limiter.allow(model.username, ip):
        raise HTTPException(status_code=429, detail="Too many login attempts. Try again later.",
                            headers={"Retry-After": "60"})
    response.headers["Cache-Control"] = "no-store"
    response.headers["Pragma"] = "no-cache"
    with translate_auth_errors():
        return auth_service.login(connection, model)


@router.get("/me", response_model=UserResponse)
def me(user: CurrentUser):
    return user


@router.post("/change-password", status_code=204, response_class=Response)
def change_password(model: ChangePassword, request: Request, user: CurrentUser, connection: DatabaseConnection):
    ip = request.client.host if request.client else "unknown"
    if not security.login_limiter.allow("change:" + str(user.id), ip):
        raise HTTPException(status_code=429, detail="Too many attempts. Try again later.",
                            headers={"Retry-After": "60"})
    with translate_auth_errors():
        auth_service.change_password(connection, user.id, model)
    return Response(status_code=204)
