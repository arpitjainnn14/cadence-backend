import uuid
from datetime import date
from decimal import Decimal

from sqlalchemy import delete, func, select, update
from sqlalchemy.orm import Session, selectinload

from app.ious.models import IouItem
from app.shared.enums import IouDirection
from app.savings.models import PotEntry, SavingsPot


class SavingsRepository:
    def __init__(self, db: Session) -> None:
        self.db = db

    # pots
    def list_pots(self, include_archived: bool = False) -> list[SavingsPot]:
        stmt = select(SavingsPot).order_by(SavingsPot.sort, func.lower(SavingsPot.name))
        if not include_archived:
            stmt = stmt.where(SavingsPot.archived_at.is_(None))
        return list(self.db.scalars(stmt))

    def get_pot(self, pot_id: uuid.UUID) -> SavingsPot | None:
        return self.db.get(SavingsPot, pot_id)

    def find_pot_by_name(self, name: str) -> SavingsPot | None:
        return self.db.scalar(select(SavingsPot).where(func.lower(SavingsPot.name) == name.lower()))

    def add_pot(self, **fields: object) -> SavingsPot:
        pot = SavingsPot(**fields)
        with self.db.begin_nested():  # a unique-name clash rolls back to here and leaves the session usable
            self.db.add(pot)
            self.db.flush()
        self.db.refresh(pot)
        return pot

    def update_pot(self, pot: SavingsPot, changes: dict[str, object]) -> None:
        with self.db.begin_nested():
            for field, value in changes.items():
                setattr(pot, field, value)
            self.db.flush()

    def delete_pot(self, pot: SavingsPot) -> int:
        """Delete the pot; its entries cascade. Returns how many entries went."""
        count = self.db.scalar(select(func.count()).select_from(PotEntry).where(PotEntry.pot_id == pot.id)) or 0
        self.db.delete(pot)
        self.db.flush()
        self.db.expire_all()  # the database cleared linked IOU items' pot id
        return count

    # entries
    def balances(self, pot_ids: list[uuid.UUID]) -> dict[uuid.UUID, Decimal]:
        if not pot_ids:
            return {}
        rows = self.db.execute(
            select(PotEntry.pot_id, func.sum(PotEntry.amount)).where(PotEntry.pot_id.in_(pot_ids)).group_by(PotEntry.pot_id)
        )
        return {pot_id: total for pot_id, total in rows}

    def entries(self, pot_id: uuid.UUID) -> list[PotEntry]:
        return list(
            self.db.scalars(
                select(PotEntry)
                .where(PotEntry.pot_id == pot_id)
                .order_by(PotEntry.happened_on.desc(), PotEntry.created_at.desc(), PotEntry.id)
            )
        )

    def get_entry(self, entry_id: uuid.UUID) -> PotEntry | None:
        return self.db.get(PotEntry, entry_id)

    def add_entry(
        self,
        pot_id: uuid.UUID,
        amount: Decimal,
        happened_on: date,
        note: str | None,
        iou_repayment_id: uuid.UUID | None = None,
        plan_line_id: uuid.UUID | None = None,
    ) -> PotEntry:
        entry = PotEntry(
            pot_id=pot_id, amount=amount, happened_on=happened_on, note=note,
            iou_repayment_id=iou_repayment_id, plan_line_id=plan_line_id
        )
        self.db.add(entry)
        self.db.flush()
        return entry

    def delete_entry(self, entry: PotEntry) -> None:
        self.db.delete(entry)
        self.db.flush()

    def delete_entries_for_repayment(self, repayment_id: uuid.UUID) -> None:
        """Remove the pot entry an IOU repayment wrote (the database also cascades; this keeps the session in step)."""
        for entry in self.db.scalars(select(PotEntry).where(PotEntry.iou_repayment_id == repayment_id)):
            self.db.delete(entry)
        self.db.flush()

    def detach_entries_for_repayments(self, repayment_ids: list[uuid.UUID]) -> None:
        """Keep the pot entries these repayments wrote, as manual entries (used when an item or person is deleted)."""
        if not repayment_ids:
            return
        self.db.execute(
            update(PotEntry)
            .where(PotEntry.iou_repayment_id.in_(repayment_ids))
            .values(iou_repayment_id=None)
            .execution_options(synchronize_session="fetch")
        )

    # lent out
    def lent_items(self, pot_ids: list[uuid.UUID]) -> list[IouItem]:
        """Open 'they owe' IOU items linked to these pots (callers drop the settled ones), oldest first."""
        if not pot_ids:
            return []
        return list(
            self.db.scalars(
                select(IouItem)
                .options(selectinload(IouItem.repayments), selectinload(IouItem.person))
                .where(IouItem.savings_pot_id.in_(pot_ids), IouItem.direction == IouDirection.they_owe)
                .order_by(IouItem.happened_on, IouItem.created_at, IouItem.id)
            )
        )

    def delete_entries_for_plan_line(self, line_id: uuid.UUID) -> None:
        for entry in self.db.scalars(select(PotEntry).where(PotEntry.plan_line_id == line_id)):
            self.db.delete(entry)
        self.db.flush()
