"""Authentication and user administration contracts. Passwords are not stripped."""
from datetime import datetime
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, SecretStr, StringConstraints, field_validator, model_validator

from app.schemas import PositiveID

Role = Literal["admin", "cashier"]
Username = Annotated[str, StringConstraints(pattern=r"^[a-z0-9_.-]{3,50}$")]


class AuthSchema(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=False)


def normalize_username(value):
    return value.strip().lower() if isinstance(value, str) else value


def validate_password(value: SecretStr, minimum: int = 15) -> SecretStr:
    password = value.get_secret_value()
    if not minimum <= len(password) <= 128:
        raise ValueError(f"Password must have {minimum} to 128 characters")
    return value


class LoginRequest(AuthSchema):
    username: Username
    password: SecretStr

    @field_validator("username", mode="before")
    @classmethod
    def normalize(cls, value):
        return normalize_username(value)

    @field_validator("password")
    @classmethod
    def validate_login_password(cls, value):
        return validate_password(value, 1)


class UserCreate(AuthSchema):
    username: Username
    password: SecretStr
    role: Role = "cashier"
    is_active: bool = True

    @field_validator("username", mode="before")
    @classmethod
    def normalize(cls, value):
        return normalize_username(value)

    @field_validator("password")
    @classmethod
    def validate_new_password(cls, value):
        return validate_password(value)


class UserUpdate(AuthSchema):
    role: Role | None = None
    is_active: bool | None = None
    password: SecretStr | None = None

    @field_validator("password")
    @classmethod
    def validate_new_password(cls, value):
        return validate_password(value) if value is not None else value

    @model_validator(mode="after")
    def validate_update(self):
        if not self.model_fields_set:
            raise ValueError("At least one field must be provided")
        for field in self.model_fields_set:
            if getattr(self, field) is None:
                raise ValueError(f"{field} cannot be null")
        return self


class ChangePassword(AuthSchema):
    current_password: SecretStr
    new_password: SecretStr

    @field_validator("current_password")
    @classmethod
    def validate_current(cls, value):
        return validate_password(value, 1)

    @field_validator("new_password")
    @classmethod
    def validate_new(cls, value):
        return validate_password(value)

    @model_validator(mode="after")
    def different_password(self):
        if self.current_password.get_secret_value() == self.new_password.get_secret_value():
            raise ValueError("New password must be different")
        return self


class UserResponse(AuthSchema):
    id: PositiveID
    username: str
    role: Role
    is_active: bool
    created_at: datetime | None


class TokenResponse(AuthSchema):
    access_token: str
    token_type: Literal["bearer"] = "bearer"
    expires_in: int
    user: UserResponse


class UserQueryParams(AuthSchema):
    page: int = Field(default=1, ge=1, le=2147483647)
    page_size: int = Field(default=20, ge=1, le=100)
    is_active: bool | None = None

    @property
    def offset(self):
        return (self.page - 1) * self.page_size


class UserListResponse(AuthSchema):
    total: int = Field(ge=0)
    page: int = Field(ge=1)
    page_size: int = Field(ge=1, le=100)
    total_pages: int = Field(ge=0)
    has_next: bool
    has_previous: bool
    users: list[UserResponse]
