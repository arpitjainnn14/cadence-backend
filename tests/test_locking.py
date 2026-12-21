"""The rows that guard a double submit are locked: a second session cannot take them while the first holds them."""

from datetime import date
from decimal import Decimal

import pytest
from sqlalchemy import select
from sqlalchemy.exc import OperationalError
from sqlalchemy.orm import Session

from app.ious.models import IouItem, IouPerson
from app.ious.repository import IouRepository
from app.savings.models import CashPlan, CashPlanLine
from app.savings.plans_repository import PlanRepository
from app.shared.enums import IouDirection


@pytest.fixture
def rows(engine, db):
    """Committed rows (the `db` fixture truncates every table afterwards)."""
    with Session(engine) as s:
        person = IouPerson(name="Papa")
        s.add(person)
        s.flush()
        item = IouItem(
            person_id=person.id, direction=IouDirection.they_owe, title="Loan", amount=Decimal("100"),
            happened_on=date(2026, 12, 1),
        )
        plan = CashPlan(title="P", available=Decimal("100"), made_on=date(2026, 12, 1))
        s.add_all([item, plan])
        s.flush()
        line = CashPlanLine(plan_id=plan.id, kind="other", label="x", amount=Decimal("5"), sort=0)
        s.add(line)
        s.commit()
        return item.id, line.id


def _other_session_cannot_lock(engine, model, row_id):
    with Session(engine) as other:
        with pytest.raises(OperationalError):
            other.scalar(select(model).where(model.id == row_id).with_for_update(nowait=True))


def test_get_item_locks_row(engine, rows):
    item_id, _ = rows
    with Session(engine) as a:
        IouRepository(a).get_item(item_id, lock=True)
        _other_session_cannot_lock(engine, IouItem, item_id)


def test_get_line_locks_row(engine, rows):
    _, line_id = rows
    with Session(engine) as a:
        PlanRepository(a).get_line(line_id, lock=True)
        _other_session_cannot_lock(engine, CashPlanLine, line_id)


def test_unlocked_read_does_not_lock(engine, rows):
    item_id, _ = rows
    with Session(engine) as a:
        IouRepository(a).get_item(item_id)
        with Session(engine) as other:
            assert other.scalar(select(IouItem).where(IouItem.id == item_id).with_for_update(nowait=True)) is not None
