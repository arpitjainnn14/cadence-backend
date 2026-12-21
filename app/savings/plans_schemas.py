import uuid
from datetime import date
from typing import Annotated, Literal, Self

from pydantic import BaseModel, StringConstraints, field_validator, model_validator

from app.ious.schemas import Money, MoneyOut, _blank_to_none

Kind = Literal["card", "pot", "iou", "other"]
PlanTitle = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=60)]
Label = Annotated[str, StringConstraints(strip_whitespace=True, max_length=60)]


class LineIn(BaseModel):
    id: uuid.UUID | None = None
    kind: Kind
    ref_id: uuid.UUID | None = None
    label: Label | None = None
    amount: Money

    _blank = field_validator("label", mode="before")(_blank_to_none)


class PlanCreate(BaseModel):
    available: Money
    title: PlanTitle | None = None
    lines: list[LineIn] = []


class PlanUpdate(BaseModel):
    title: PlanTitle | None = None
    available: Money | None = None
    closed: bool | None = None

    @model_validator(mode="after")
    def _not_null(self) -> Self:
        for field in ("title", "available", "closed"):
            if field in self.model_fields_set and getattr(self, field) is None:
                raise ValueError(f"{field} cannot be null")
        return self


class DoneIn(BaseModel):
    on: date


class LineOut(BaseModel):
    id: uuid.UUID
    kind: str
    ref_id: uuid.UUID | None
    label: str
    amount: MoneyOut
    done: bool


class PlanOut(BaseModel):
    id: uuid.UUID
    title: str
    available: MoneyOut
    made_on: date
    closed: bool
    planned: MoneyOut
    left: MoneyOut
    done: MoneyOut
    lines: list[LineOut]
