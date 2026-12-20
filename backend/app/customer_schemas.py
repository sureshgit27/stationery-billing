"""Customer profile input validation and database response contracts."""
from datetime import datetime
from typing import Annotated

from pydantic import ConfigDict, Field, StringConstraints, field_validator, model_validator

from app.schemas import BaseSchema, PositiveID

CustomerName = Annotated[str, StringConstraints(min_length=1, max_length=150)]
Phone = Annotated[str, StringConstraints(min_length=1, max_length=20)]
GSTIN = Annotated[str, StringConstraints(pattern=r"^[0-9]{2}[A-Z0-9]{13}$")]
Address = Annotated[str, StringConstraints(min_length=1, max_length=2000)]
StateCode = Annotated[str, StringConstraints(pattern=r"^[0-9]{2}$")]


def validate_state_match(gstin: str | None, state_code: str | None) -> None:
    """Local consistency check only, not official GST registration validation."""
    if gstin is not None and state_code is not None and gstin[:2] != state_code:
        raise ValueError("GSTIN prefix must match the customer state code")


class _CustomerInput(BaseSchema):
    @field_validator("gstin", mode="before", check_fields=False)
    @classmethod
    def normalize_gstin(cls, value):
        return value.strip().upper() if isinstance(value, str) else value

    @field_validator("phone", check_fields=False)
    @classmethod
    def validate_phone(cls, value):
        if value is not None:
            allowed = set("0123456789+()- .")
            if not set(value) <= allowed or not any(c in "0123456789" for c in value):
                raise ValueError("Phone must contain digits and optional phone punctuation")
        return value


class CustomerCreate(_CustomerInput):
    name: CustomerName
    phone: Phone | None = None
    gstin: GSTIN | None = None
    address: Address | None = None
    state_code: StateCode | None = None
    is_active: bool = True

    @model_validator(mode="after")
    def check_state(self):
        validate_state_match(self.gstin, self.state_code)
        return self


class CustomerUpdate(_CustomerInput):
    name: CustomerName | None = None
    phone: Phone | None = None
    gstin: GSTIN | None = None
    address: Address | None = None
    state_code: StateCode | None = None
    is_active: bool | None = None

    @model_validator(mode="after")
    def validate_update(self):
        if not self.model_fields_set:
            raise ValueError("At least one field must be provided")
        for name in self.model_fields_set & {"name", "is_active"}:
            if getattr(self, name) is None:
                raise ValueError(f"{name} cannot be null")
        validate_state_match(self.gstin, self.state_code)
        return self


class CustomerResponse(BaseSchema):
    # Read existing records exactly as stored, even if they predate the new
    # input validation. The database permits nullable contact fields/timestamp.
    model_config = ConfigDict(str_strip_whitespace=False, extra="forbid")

    id: PositiveID
    name: str
    phone: str | None
    gstin: str | None
    address: str | None
    state_code: str | None
    is_active: bool
    created_at: datetime | None


class CustomerQueryParams(BaseSchema):
    page: int = Field(default=1, ge=1, le=2147483647)
    page_size: int = Field(default=20, ge=1, le=100)
    is_active: bool = True
    search: CustomerName | None = None

    @property
    def offset(self) -> int:
        return (self.page - 1) * self.page_size


class CustomerListResponse(BaseSchema):
    total: int = Field(ge=0)
    page: int = Field(ge=1)
    page_size: int = Field(ge=1, le=100)
    total_pages: int = Field(ge=0)
    has_next: bool
    has_previous: bool
    customers: list[CustomerResponse]
