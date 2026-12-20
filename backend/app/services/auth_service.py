"""Authentication, admin user management and password changes."""
from app import security, user_crud as users
from app.auth_schemas import ChangePassword, LoginRequest, TokenResponse, UserCreate, UserResponse, UserUpdate
from app.database import transaction


class InvalidCredentialsError(Exception):
    pass


class UserNotFoundError(Exception):
    pass


class UserConflictError(Exception):
    pass


class AdminRequiredError(Exception):
    pass


def public_user(row: dict) -> UserResponse:
    # Select fields explicitly; never serialize password_hash.
    return UserResponse.model_validate({key: row[key] for key in (
        "id", "username", "role", "is_active", "created_at"
    )})


def login(connection, request: LoginRequest) -> TokenResponse:
    if connection.in_transaction:
        raise RuntimeError("Login requires a fresh connection")
    try:
        row = users.get_user_by_username(connection, request.username)
    finally:
        if connection.in_transaction:
            connection.rollback()
    stored = row["password_hash"] if row is not None else None
    valid = security.verify_password(request.password.get_secret_value(), stored)
    if not valid or row is None or not row["is_active"]:
        raise InvalidCredentialsError("Invalid username or password")
    return TokenResponse(access_token=security.create_access_token(row),
                         expires_in=security.TOKEN_SECONDS, user=public_user(row))


def _lock_admins(connection, actor_id: int):
    active_ids = users.lock_active_admin_ids(connection)
    if actor_id not in active_ids:
        raise AdminRequiredError("Administrator access required")
    return active_ids


def _lock_user(connection, user_id: int):
    row = users.lock_user(connection, user_id)
    if row is None:
        raise UserNotFoundError("User not found")
    return row


def _response(connection, user_id):
    row = users.get_public_user(connection, user_id)
    if row is None:
        raise RuntimeError("Saved user not found")
    return public_user(row)


def create_user(connection, actor_id: int, model: UserCreate) -> UserResponse:
    hashed = security.hash_password(model.password.get_secret_value())
    with transaction(connection):
        _lock_admins(connection, actor_id)
        user_id = users.insert_user(connection, model.username, hashed, model.role, model.is_active)
        return _response(connection, user_id)


def update_user(connection, actor_id: int, user_id: int, model: UserUpdate) -> UserResponse:
    changes = model.model_dump(exclude_unset=True, exclude={"password"})
    if model.password is not None:
        changes["password_hash"] = security.hash_password(model.password.get_secret_value())
    with transaction(connection):
        admin_ids = _lock_admins(connection, actor_id)
        current = _lock_user(connection, user_id)
        future_role = changes.get("role", current["role"])
        future_active = changes.get("is_active", current["is_active"])
        if user_id in admin_ids and (future_role != "admin" or not future_active) and len(admin_ids) == 1:
            raise UserConflictError("Cannot remove the last active administrator")
        if not current["is_active"] and future_active and "password_hash" not in changes:
            raise UserConflictError("Reactivating an account requires a new password")
        users.update_user(connection, user_id, changes)
        return _response(connection, user_id)


def deactivate_user(connection, actor_id: int, user_id: int) -> None:
    with transaction(connection):
        admin_ids = _lock_admins(connection, actor_id)
        current = _lock_user(connection, user_id)
        if user_id in admin_ids and len(admin_ids) == 1:
            raise UserConflictError("Cannot deactivate the last active administrator")
        if current["is_active"]:
            users.deactivate_user(connection, user_id)


def change_password(connection, user_id: int, model: ChangePassword) -> None:
    new_hash = security.hash_password(model.new_password.get_secret_value())
    with transaction(connection):
        row = _lock_user(connection, user_id)
        if not row["is_active"] or not security.verify_password(model.current_password.get_secret_value(), row["password_hash"]):
            raise InvalidCredentialsError("Invalid current password")
        users.update_user(connection, user_id, {"password_hash": new_hash})
