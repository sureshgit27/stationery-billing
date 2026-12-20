"""Administrator-only user management endpoints."""
from typing import Annotated

from fastapi import APIRouter, HTTPException, Path, Query, Response

from app import user_crud
from app.auth_schemas import UserCreate, UserListResponse, UserQueryParams, UserResponse, UserUpdate
from app.dependencies import AdminUser, DatabaseConnection
from app.routers.auth import translate_auth_errors
from app.services import auth_service

router = APIRouter(prefix="/api/users", tags=["Users"])
UserID = Annotated[int, Path(gt=0, le=18446744073709551615)]


@router.get("", response_model=UserListResponse)
def list_users(params: Annotated[UserQueryParams, Query()], admin: AdminUser,
               connection: DatabaseConnection):
    with translate_auth_errors():
        connection.start_transaction(isolation_level="REPEATABLE READ", readonly=True)
        try:
            return user_crud.list_users(connection, params)
        finally:
            connection.rollback()


@router.get("/{user_id}", response_model=UserResponse)
def read_user(user_id: UserID, admin: AdminUser, connection: DatabaseConnection):
    with translate_auth_errors():
        row = user_crud.get_public_user(connection, user_id)
        if row is None:
            raise HTTPException(status_code=404, detail="User not found")
        return auth_service.public_user(row)


@router.post("", response_model=UserResponse, status_code=201)
def add_user(model: UserCreate, admin: AdminUser, connection: DatabaseConnection):
    with translate_auth_errors():
        return auth_service.create_user(connection, admin.id, model)


@router.put("/{user_id}", response_model=UserResponse)
def edit_user(user_id: UserID, model: UserUpdate, admin: AdminUser, connection: DatabaseConnection):
    with translate_auth_errors():
        return auth_service.update_user(connection, admin.id, user_id, model)


@router.delete("/{user_id}", status_code=204, response_class=Response)
def remove_user(user_id: UserID, admin: AdminUser, connection: DatabaseConnection):
    with translate_auth_errors():
        auth_service.deactivate_user(connection, admin.id, user_id)
    return Response(status_code=204)
