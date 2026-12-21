import uuid
from datetime import date, datetime
from decimal import Decimal

from sqlalchemy import CheckConstraint, Date, DateTime, ForeignKey, Index, Numeric, String, Uuid, func, text
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.core.db import Base


class SavingsPot(Base):
    __tablename__ = "savings_pots"
    __table_args__ = (
        Index("uq_savings_pots_name_lower", func.lower(text("name")), unique=True),
        CheckConstraint("target IS NULL OR target > 0", name="ck_savings_pots_target_positive"),
    )

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    name: Mapped[str] = mapped_column(String)
    place: Mapped[str | None] = mapped_column(String)
    color: Mapped[str | None] = mapped_column(String)
    target: Mapped[Decimal | None] = mapped_column(Numeric(12, 2))
    sort: Mapped[int] = mapped_column(default=0, server_default=text("0"))
    note: Mapped[str | None] = mapped_column(String)
    archived_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class PotEntry(Base):
    """One signed movement in a pot (+ in, - out). A pot's balance is the sum of its entries."""

    __tablename__ = "pot_entries"
    __table_args__ = (CheckConstraint("amount <> 0", name="ck_pot_entries_amount_nonzero"),)

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    pot_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("savings_pots.id", ondelete="CASCADE"), index=True)
    amount: Mapped[Decimal] = mapped_column(Numeric(12, 2))
    happened_on: Mapped[date] = mapped_column(Date)
    note: Mapped[str | None] = mapped_column(String)
    iou_repayment_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("iou_repayments.id", ondelete="CASCADE"), unique=True
    )
    plan_line_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("cash_plan_lines.id", ondelete="SET NULL"))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())

    @property
    def source(self) -> str:
        if self.iou_repayment_id is not None:
            return "iou"
        if self.plan_line_id is not None:
            return "plan"
        return "manual"


class CashPlan(Base):
    __tablename__ = "cash_plans"
    __table_args__ = (CheckConstraint("available > 0", name="ck_cash_plans_available_positive"),)

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    title: Mapped[str] = mapped_column(String)
    available: Mapped[Decimal] = mapped_column(Numeric(12, 2))
    made_on: Mapped[date] = mapped_column(Date)
    closed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())

    lines: Mapped[list["CashPlanLine"]] = relationship(
        back_populates="plan", cascade="all, delete-orphan", passive_deletes=True, order_by="CashPlanLine.sort"
    )


class CashPlanLine(Base):
    """One planned payment. The label is a snapshot, so a past plan survives its card or pot being deleted."""

    __tablename__ = "cash_plan_lines"
    __table_args__ = (
        CheckConstraint("amount > 0", name="ck_cash_plan_lines_amount_positive"),
        CheckConstraint("kind IN ('card', 'pot', 'iou', 'other')", name="ck_cash_plan_lines_kind"),
        CheckConstraint(
            "(kind = 'card' OR payment_method_id IS NULL) AND (kind = 'pot' OR pot_id IS NULL) "
            "AND (kind = 'iou' OR iou_item_id IS NULL)",
            name="ck_cash_plan_lines_refs_match_kind",
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    plan_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("cash_plans.id", ondelete="CASCADE"), index=True)
    kind: Mapped[str] = mapped_column(String)
    payment_method_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("payment_methods.id", ondelete="SET NULL"))
    pot_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("savings_pots.id", ondelete="SET NULL"))
    iou_item_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("iou_items.id", ondelete="SET NULL"))
    label: Mapped[str] = mapped_column(String)
    amount: Mapped[Decimal] = mapped_column(Numeric(12, 2))
    done_at: Mapped[date | None] = mapped_column(Date)
    # The repayment a ticked IOU line wrote, so unticking can remove exactly that one.
    iou_repayment_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("iou_repayments.id", ondelete="SET NULL"))
    sort: Mapped[int] = mapped_column(default=0, server_default=text("0"))

    plan: Mapped[CashPlan] = relationship(back_populates="lines")

    @property
    def ref_id(self) -> uuid.UUID | None:
        return self.payment_method_id or self.pot_id or self.iou_item_id
