import uuid
from datetime import date, datetime
from decimal import Decimal

from sqlalchemy import CheckConstraint, Date, DateTime, ForeignKey, Index, Numeric, String, Uuid, func, text
from sqlalchemy.orm import Mapped, mapped_column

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
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())

    @property
    def source(self) -> str:
        if self.iou_repayment_id is not None:
            return "iou"
        return "manual"
