"""Live-account authorization for every protected API request."""
import hmac
import logging
from typing import Annotated

from fastapi import Depends, HTTPException, Request
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from mysql.connector import Error
from mysql.connector.pooling import PooledMySQLConnection

from app import security, user_crud
from app.auth_schemas import UserResponse
from app.database import get_db_connection
from app.services.auth_service import public_user

logger = logging.getLogger(__name__)
DatabaseConnection = Annotated[PooledMySQLConnection, Depends(get_db_connection)]
bearer = HTTPBearer(auto_error=False)


def unauthorized():
    return HTTPException(status_code=401, detail="Invalid or missing access token",
                         headers={"WWW-Authenticate": "Bearer"})


def get_token_claims(credentials: Annotated[HTTPAuthorizationCredentials | None, Depends(bearer)]) -> dict:
    if credentials is None:
        raise unauthorized()
    try:
        return security.decode_access_token(credentials.credentials)
    except security.InvalidAccessToken as exc:
        raise unauthorized() from exc
    except security.SecurityConfigurationError as exc:
        raise HTTPException(status_code=503, detail="Authentication temporarily unavailable") from exc


def get_current_user(claims: Annotated[dict, Depends(get_token_claims)],
                     connection: DatabaseConnection) -> UserResponse:
    try:
        if connection.in_transaction:
            raise RuntimeError("Authentication requires a fresh connection")
        try:
            row = user_crud.get_user_credentials(connection, int(claims["sub"]))
        finally:
            # End the authorization read before a write transaction starts.
            if connection.in_transaction:
                connection.rollback()
        if row is None or not row["is_active"] or row["role"] != claims["role"]:
            raise unauthorized()
        cv = security.credential_version(row["password_hash"], security.signing_key())
        if not hmac.compare_digest(claims["cv"], cv):
            raise unauthorized()
        return public_user(row)
    except (security.SecurityConfigurationError, Error) as exc:
        logger.error("Authentication temporarily unavailable: %s", type(exc).__name__)
        raise HTTPException(status_code=503, detail="Authentication temporarily unavailable") from exc


CurrentUser = Annotated[UserResponse, Depends(get_current_user)]


def require_admin(user: CurrentUser) -> UserResponse:
    if user.role != "admin":
        raise HTTPException(status_code=403, detail="Administrator access required")
    return user


AdminUser = Annotated[UserResponse, Depends(require_admin)]


def require_catalog_access(request: Request, user: CurrentUser) -> UserResponse:
    if request.method not in {"GET", "HEAD"} and user.role != "admin":
        raise HTTPException(status_code=403, detail="Administrator access required")
    return user


def require_customer_access(request: Request, user: CurrentUser) -> UserResponse:
    if request.method not in {"GET", "HEAD", "POST"} and user.role != "admin":
        raise HTTPException(status_code=403, detail="Administrator access required")
    return user
