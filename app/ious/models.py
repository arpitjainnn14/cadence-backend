import uuid
from datetime import date, datetime
from decimal import Decimal

from sqlalchemy import CheckConstraint, Date, DateTime, ForeignKey, Index, Numeric, String, UniqueConstraint, Uuid, func, text
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.core.db import Base
from app.shared.db_types import pg_enum
from app.shared.enums import IouDirection


class IouPerson(Base):
    __tablename__ = "iou_people"
    __table_args__ = (Index("uq_iou_people_name_lower", func.lower(text("name")), unique=True),)

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    name: Mapped[str] = mapped_column(String)
    note: Mapped[str | None] = mapped_column(String)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())

    items: Mapped[list["IouItem"]] = relationship(
        back_populates="person", cascade="all, delete-orphan", passive_deletes=True
    )


class IouItem(Base):
    __tablename__ = "iou_items"
    __table_args__ = (CheckConstraint("amount > 0", name="ck_iou_items_amount_positive"),)

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    person_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("iou_people.id", ondelete="CASCADE"), index=True)
    direction: Mapped[IouDirection] = mapped_column(pg_enum(IouDirection, "iou_direction"))
    title: Mapped[str] = mapped_column(String)
    amount: Mapped[Decimal] = mapped_column(Numeric(12, 2))
    happened_on: Mapped[date] = mapped_column(Date)
    due_on: Mapped[date | None] = mapped_column(Date, index=True)
    payment_method_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("payment_methods.id", ondelete="SET NULL"))
    destination: Mapped[str | None] = mapped_column(String)
    savings_pot_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("savings_pots.id", ondelete="SET NULL"), index=True
    )
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())

    person: Mapped[IouPerson] = relationship(back_populates="items")
    repayments: Mapped[list["IouRepayment"]] = relationship(
        back_populates="item",
        cascade="all, delete-orphan",
        passive_deletes=True,
        order_by="(IouRepayment.paid_on, IouRepayment.created_at)",
    )

    @property
    def repaid(self) -> Decimal:
        return sum((r.amount for r in self.repayments), Decimal("0.00"))

    @property
    def remaining(self) -> Decimal:
        return self.amount - self.repaid

    @property
    def settled(self) -> bool:
        return self.remaining <= 0


class IouRepayment(Base):
    __tablename__ = "iou_repayments"
    __table_args__ = (CheckConstraint("amount > 0", name="ck_iou_repayments_amount_positive"),)

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    item_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("iou_items.id", ondelete="CASCADE"), index=True)
    amount: Mapped[Decimal] = mapped_column(Numeric(12, 2))
    paid_on: Mapped[date] = mapped_column(Date)
    note: Mapped[str | None] = mapped_column(String)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())

    item: Mapped[IouItem] = relationship(back_populates="repayments")


class IouReminderLog(Base):
    """One row per (item, due date) already reminded, so a due-date push is never sent twice."""

    __tablename__ = "iou_reminder_log"
    __table_args__ = (UniqueConstraint("item_id", "due_on", name="uq_iou_reminder_log_item_due"),)

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    item_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("iou_items.id", ondelete="CASCADE"))
    due_on: Mapped[date] = mapped_column(Date)
    sent_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
