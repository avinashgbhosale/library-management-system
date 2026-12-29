import re
from datetime import datetime
from typing import Annotated, Literal

from pydantic import AfterValidator, BaseModel, ConfigDict, Field, field_validator

Role = Literal["librarian", "member"]

_EMAIL = re.compile(r"[^@\s]+@[^@\s.]+(\.[^@\s.]+)+")


def _email(value: str) -> str:
    value = value.strip().lower()
    if len(value) > 255 or not _EMAIL.fullmatch(value):
        raise ValueError("not a valid email address")
    return value


Email = Annotated[str, AfterValidator(_email)]


class ORM(BaseModel):
    model_config = ConfigDict(from_attributes=True)


class LoginIn(BaseModel):
    email: str
    password: str


class PasswordChange(BaseModel):
    current_password: str
    new_password: str = Field(min_length=8, max_length=72)


class UserOut(ORM):
    id: int
    name: str
    email: str
    phone: str
    role: Role
    active: bool
    created_at: datetime


class MemberOut(UserOut):
    active_loans: int = 0
    unpaid_fines: int = 0


class UserCreate(BaseModel):
    name: str = Field(min_length=1, max_length=120)
    email: Email
    phone: str = Field(default="", max_length=30)
    password: str = Field(min_length=8, max_length=72)
    role: Role = "member"

    @field_validator("name")
    @classmethod
    def _strip(cls, v: str) -> str:
        v = v.strip()
        if not v:
            raise ValueError("must not be blank")
        return v


class UserUpdate(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=120)
    email: Email | None = None
    phone: str | None = Field(default=None, max_length=30)
    password: str | None = Field(default=None, min_length=8, max_length=72)
    role: Role | None = None
    active: bool | None = None


class TokenOut(BaseModel):
    access_token: str
    token_type: str = "bearer"
    user: UserOut


class BookBase(BaseModel):
    title: str = Field(min_length=1, max_length=255)
    author: str = Field(min_length=1, max_length=255)
    isbn: str | None = Field(default=None, max_length=20)
    category: str = Field(default="", max_length=80)
    publisher: str = Field(default="", max_length=160)
    year: int | None = Field(default=None, ge=0, le=2100)
    shelf: str = Field(default="", max_length=40)
    description: str = Field(default="", max_length=4000)
    total_copies: int = Field(default=1, ge=0, le=10000)

    @field_validator("title", "author", "category", "publisher", "shelf")
    @classmethod
    def _strip(cls, v: str) -> str:
        return v.strip()

    @field_validator("isbn")
    @classmethod
    def _isbn(cls, v: str | None) -> str | None:
        if v is None:
            return None
        v = v.replace("-", "").replace(" ", "").upper()
        if not v:
            return None
        if len(v) not in (10, 13) or not v[:-1].isdigit() or not (v[-1].isdigit() or v[-1] == "X"):
            raise ValueError("ISBN must have 10 or 13 digits")
        return v


class BookCreate(BookBase):
    pass


class BookUpdate(BookBase):
    pass


class BookOut(ORM):
    id: int
    title: str
    author: str
    isbn: str | None
    category: str
    publisher: str
    year: int | None
    shelf: str
    description: str
    total_copies: int
    available_copies: int = 0
    reservations: int = 0


class BookPage(BaseModel):
    items: list[BookOut]
    total: int
    page: int
    page_size: int


class LoanCreate(BaseModel):
    book_id: int
    user_id: int
    days: int | None = Field(default=None, ge=1, le=365)


class LoanOut(BaseModel):
    id: int
    book_id: int
    book_title: str
    book_author: str
    user_id: int
    user_name: str
    user_email: str
    issued_at: datetime
    due_at: datetime
    returned_at: datetime | None
    renewals: int
    status: Literal["active", "overdue", "returned"]
    days_overdue: int
    fine: int
    fine_paid: bool


class ReservationCreate(BaseModel):
    book_id: int
    user_id: int | None = None


class ReservationOut(BaseModel):
    id: int
    book_id: int
    book_title: str
    user_id: int
    user_name: str
    created_at: datetime
    status: str
    position: int | None
    ready: bool
