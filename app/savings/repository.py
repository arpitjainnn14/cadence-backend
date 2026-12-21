import uuid
from datetime import date
from decimal import Decimal

from sqlalchemy import delete, func, select
from sqlalchemy.orm import Session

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
        self.db.add(pot)
        self.db.flush()
        self.db.refresh(pot)
        return pot

    def update_pot(self, pot: SavingsPot, changes: dict[str, object]) -> None:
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

    def add_entry(self, pot_id: uuid.UUID, amount: Decimal, happened_on: date, note: str | None) -> PotEntry:
        entry = PotEntry(pot_id=pot_id, amount=amount, happened_on=happened_on, note=note)
        self.db.add(entry)
        self.db.flush()
        return entry

    def delete_entry(self, entry: PotEntry) -> None:
        self.db.delete(entry)
        self.db.flush()
