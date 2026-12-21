import uuid
from datetime import date

from sqlalchemy import select
from sqlalchemy.orm import Session, selectinload

from app.savings.models import CashPlan, CashPlanLine


class PlanRepository:
    def __init__(self, db: Session) -> None:
        self.db = db

    def list_plans(self, open_: bool | None) -> list[CashPlan]:
        stmt = (
            select(CashPlan)
            .options(selectinload(CashPlan.lines))
            .order_by(CashPlan.closed_at.is_not(None), CashPlan.made_on.desc(), CashPlan.created_at.desc(), CashPlan.id)
        )
        if open_ is True:
            stmt = stmt.where(CashPlan.closed_at.is_(None))
        elif open_ is False:
            stmt = stmt.where(CashPlan.closed_at.is_not(None))
        return list(self.db.scalars(stmt))

    def get_plan(self, plan_id: uuid.UUID) -> CashPlan | None:
        return self.db.scalar(select(CashPlan).options(selectinload(CashPlan.lines)).where(CashPlan.id == plan_id))

    def open_plan(self) -> CashPlan | None:
        return self.db.scalar(select(CashPlan).where(CashPlan.closed_at.is_(None)).limit(1))

    def add_plan(self, title: str, available, made_on: date) -> CashPlan:
        plan = CashPlan(title=title, available=available, made_on=made_on)
        self.db.add(plan)
        self.db.flush()
        self.db.refresh(plan, ["lines"])
        return plan

    def update_plan(self, plan: CashPlan, changes: dict[str, object]) -> None:
        for field, value in changes.items():
            setattr(plan, field, value)
        self.db.flush()

    def delete_plan(self, plan: CashPlan) -> None:
        self.db.delete(plan)
        self.db.flush()

    def get_line(self, line_id: uuid.UUID, lock: bool = False) -> CashPlanLine | None:
        """`lock=True` takes the row lock (and re-reads fresh state), so a double submit waits its turn."""
        if not lock:
            return self.db.get(CashPlanLine, line_id)
        stmt = select(CashPlanLine).where(CashPlanLine.id == line_id).with_for_update()
        return self.db.scalar(stmt.execution_options(populate_existing=True))

    def add_line(self, plan: CashPlan, **fields: object) -> CashPlanLine:
        line = CashPlanLine(plan_id=plan.id, **fields)
        self.db.add(line)
        self.db.flush()
        return line

    def update_line(self, line: CashPlanLine, changes: dict[str, object]) -> None:
        for field, value in changes.items():
            setattr(line, field, value)
        self.db.flush()

    def delete_line(self, line: CashPlanLine) -> None:
        self.db.delete(line)
        self.db.flush()

    def refresh_lines(self, plan: CashPlan) -> None:
        self.db.expire(plan, ["lines"])
        self.db.refresh(plan, ["lines"])
