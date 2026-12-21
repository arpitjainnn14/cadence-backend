import uuid
from datetime import date
from decimal import Decimal
from typing import Annotated

from pydantic import BaseModel, Field, StringConstraints, field_validator, model_validator

from app.ious.schemas import Money, MoneyOut, Note, _blank_to_none

PotName = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=60)]
Place = Annotated[str, StringConstraints(strip_whitespace=True, max_length=60)]
Color = Annotated[str, StringConstraints(pattern=r"^#[0-9A-Fa-f]{6}$")]
# Signed movement: + in, - out, never zero.
SignedMoney = Annotated[Decimal, Field(max_digits=12, decimal_places=2)]
Balance = Annotated[Decimal, Field(ge=0, max_digits=12, decimal_places=2)]


def _lowercase(value: str | None) -> str | None:
    return value.lower() if value is not None else None


def _nonzero(value: Decimal) -> Decimal:
    if value == 0:
        raise ValueError("amount cannot be zero")
    return value


class PotCreate(BaseModel):
    name: PotName
    place: Place | None = None
    color: Color | None = None
    target: Money | None = None
    note: Note | None = None
    opening_balance: Balance | None = None

    _blank = field_validator("place", "note", "color", mode="before")(_blank_to_none)
    _lower = field_validator("color")(_lowercase)


class PotUpdate(BaseModel):
    name: PotName | None = None
    place: Place | None = None
    color: Color | None = None
    target: Money | None = None
    note: Note | None = None
    sort: int | None = Field(default=None, ge=-1_000_000, le=1_000_000)
    archived: bool | None = None

    _blank = field_validator("place", "note", "color", mode="before")(_blank_to_none)
    _lower = field_validator("color")(_lowercase)

    @model_validator(mode="after")
    def _required_not_null(self):
        for field in ("name", "sort", "archived"):
            if field in self.model_fields_set and getattr(self, field) is None:
                raise ValueError(f"{field} cannot be null")
        return self


class EntryCreate(BaseModel):
    amount: SignedMoney
    happened_on: date
    note: Note | None = None

    _blank = field_validator("note", mode="before")(_blank_to_none)
    _nz = field_validator("amount")(_nonzero)


class BalanceSet(BaseModel):
    balance: Balance
    happened_on: date


class LentItemOut(BaseModel):
    iou_item_id: uuid.UUID
    person_name: str
    title: str
    remaining: MoneyOut


class EntryOut(BaseModel):
    id: uuid.UUID
    amount: MoneyOut
    happened_on: date
    note: str | None
    source: str


class PotOut(BaseModel):
    id: uuid.UUID
    name: str
    place: str | None
    color: str | None
    target: MoneyOut | None
    note: str | None
    balance: MoneyOut
    lent_out: MoneyOut
    total: MoneyOut
    progress: float | None
    lent_items: list[LentItemOut]


class PotDetailOut(PotOut):
    entries: list[EntryOut]


class PotDeleted(BaseModel):
    deleted_entries: int


class SummaryOut(BaseModel):
    saved: MoneyOut
    returning: MoneyOut
