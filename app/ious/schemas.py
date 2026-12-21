import uuid
from datetime import date
from decimal import Decimal
from typing import Annotated, Self

from pydantic import BaseModel, Field, PlainSerializer, StringConstraints, field_validator, model_validator

from app.shared.enums import IouDirection

# Output amounts always carry two decimals ("2400.00"), whether or not the row was re-read from the database.
MoneyOut = Annotated[Decimal, PlainSerializer(lambda d: f"{d.quantize(Decimal('0.01')):f}", return_type=str)]
Money = Annotated[Decimal, Field(gt=0, max_digits=12, decimal_places=2)]
PersonName = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=60)]
Note = Annotated[str, StringConstraints(strip_whitespace=True, max_length=200)]
Title = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=80)]
Destination = Annotated[str, StringConstraints(strip_whitespace=True, max_length=80)]


def _blank_to_none(value: object) -> object:
    return (value.strip() or None) if isinstance(value, str) else value


class PersonCreate(BaseModel):
    name: PersonName
    note: Note | None = None

    _blank = field_validator("note", mode="before")(_blank_to_none)


class PersonUpdate(BaseModel):
    name: PersonName | None = None
    note: Note | None = None

    _blank = field_validator("note", mode="before")(_blank_to_none)

    @field_validator("name")
    @classmethod
    def _name_not_null(cls, value: str | None) -> str | None:
        if value is None:
            raise ValueError("name cannot be null")
        return value


class ItemCreate(BaseModel):
    person_id: uuid.UUID | None = None
    person_name: PersonName | None = None
    direction: IouDirection
    title: Title
    amount: Money
    happened_on: date
    due_on: date | None = None
    payment_method_id: uuid.UUID | None = None
    destination: Destination | None = None
    savings_pot_id: uuid.UUID | None = None

    _blank = field_validator("destination", mode="before")(_blank_to_none)

    @model_validator(mode="after")
    def _one_person_ref(self) -> Self:
        if (self.person_id is None) == (self.person_name is None):
            raise ValueError("give exactly one of person_id or person_name")
        return self


class ItemUpdate(BaseModel):
    direction: IouDirection | None = None
    title: Title | None = None
    amount: Money | None = None
    happened_on: date | None = None
    due_on: date | None = None
    payment_method_id: uuid.UUID | None = None
    destination: Destination | None = None
    savings_pot_id: uuid.UUID | None = None

    _blank = field_validator("destination", mode="before")(_blank_to_none)

    @model_validator(mode="after")
    def _required_not_null(self) -> Self:
        for field in ("direction", "title", "amount", "happened_on"):
            if field in self.model_fields_set and getattr(self, field) is None:
                raise ValueError(f"{field} cannot be null")
        return self


class RepaymentCreate(BaseModel):
    amount: Money
    paid_on: date
    note: Note | None = None
    to_pot: bool = True

    _blank = field_validator("note", mode="before")(_blank_to_none)


class RepaymentOut(BaseModel):
    id: uuid.UUID
    amount: MoneyOut
    paid_on: date
    note: str | None


class ItemOut(BaseModel):
    id: uuid.UUID
    person_id: uuid.UUID
    direction: IouDirection
    title: str
    amount: MoneyOut
    repaid: MoneyOut
    remaining: MoneyOut
    settled: bool
    happened_on: date
    due_on: date | None
    payment_method_id: uuid.UUID | None
    destination: str | None
    savings_pot_id: uuid.UUID | None
    repayments: list[RepaymentOut]


class PersonOut(BaseModel):
    id: uuid.UUID
    name: str
    note: str | None
    you_get: MoneyOut
    you_give: MoneyOut
    net: MoneyOut
    open_items: int
    next_due_on: date | None


class PersonDetailOut(PersonOut):
    items: list[ItemOut]


class PersonDeleted(BaseModel):
    deleted_items: int


class SummaryOut(BaseModel):
    you_get: MoneyOut
    you_give: MoneyOut
