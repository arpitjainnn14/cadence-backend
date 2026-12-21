import uuid
from datetime import date

from sqlalchemy import func, select
from sqlalchemy.orm import Session, selectinload

from app.ious.models import IouItem, IouPerson, IouRepayment

_LOAD = selectinload(IouPerson.items).selectinload(IouItem.repayments)


class IouRepository:
    def __init__(self, db: Session) -> None:
        self.db = db

    # people
    def list_people(self) -> list[IouPerson]:
        """Every person with items and repayments loaded (single-owner app: the data is small)."""
        return list(self.db.scalars(select(IouPerson).options(_LOAD)))

    def get_person(self, person_id: uuid.UUID) -> IouPerson | None:
        return self.db.scalar(select(IouPerson).options(_LOAD).where(IouPerson.id == person_id))

    def find_person_by_name(self, name: str) -> IouPerson | None:
        """The person whose name equals `name`, ignoring case."""
        return self.db.scalar(select(IouPerson).options(_LOAD).where(func.lower(IouPerson.name) == name.lower()))

    def add_person(self, name: str, note: str | None) -> IouPerson:
        person = IouPerson(name=name, note=note)
        with self.db.begin_nested():  # a unique-name clash rolls back to here and leaves the session usable
            self.db.add(person)
            self.db.flush()
        self.db.refresh(person, ["items"])
        return person

    def update_person(self, person: IouPerson, changes: dict[str, object]) -> None:
        with self.db.begin_nested():
            for field, value in changes.items():
                setattr(person, field, value)
            self.db.flush()

    def delete_person(self, person: IouPerson) -> int:
        """Delete the person (items and repayments cascade); returns how many items went."""
        count = len(person.items)
        self.db.delete(person)
        self.db.flush()
        return count

    # items
    def get_item(self, item_id: uuid.UUID, lock: bool = False) -> IouItem | None:
        """`lock=True` takes the row lock (and re-reads fresh state), so a double submit waits its turn."""
        stmt = select(IouItem).options(selectinload(IouItem.repayments)).where(IouItem.id == item_id)
        if lock:
            stmt = stmt.with_for_update().execution_options(populate_existing=True)
        return self.db.scalar(stmt)

    def add_item(self, person: IouPerson, **fields: object) -> IouItem:
        item = IouItem(person_id=person.id, **fields)
        self.db.add(item)
        self.db.flush()
        self.db.refresh(item, ["repayments"])
        self.db.expire(person, ["items"])
        return item

    def update_item(self, item: IouItem, changes: dict[str, object]) -> None:
        for field, value in changes.items():
            setattr(item, field, value)
        self.db.flush()

    def delete_item(self, item: IouItem) -> None:
        person_id = item.person_id
        self.db.delete(item)
        self.db.flush()
        person = self.db.get(IouPerson, person_id)
        if person is not None:
            self.db.expire(person, ["items"])

    def open_items_due_on(self, day: date) -> list[IouItem]:
        """Items due `day` (callers skip the settled ones), oldest first."""
        return list(
            self.db.scalars(
                select(IouItem)
                .options(selectinload(IouItem.repayments), selectinload(IouItem.person))
                .where(IouItem.due_on == day)
                .order_by(IouItem.created_at, IouItem.id)
            )
        )

    # repayments
    def get_repayment(self, repayment_id: uuid.UUID) -> IouRepayment | None:
        return self.db.get(IouRepayment, repayment_id)

    def add_repayment(self, item: IouItem, amount, paid_on: date, note: str | None) -> IouRepayment:
        repayment = IouRepayment(item_id=item.id, amount=amount, paid_on=paid_on, note=note)
        self.db.add(repayment)
        self.db.flush()
        self.db.refresh(item, ["repayments"])
        return repayment

    def delete_repayment(self, repayment: IouRepayment) -> IouItem:
        item = self.get_item(repayment.item_id)
        assert item is not None
        self.db.delete(repayment)
        self.db.flush()
        self.db.refresh(item, ["repayments"])
        return item
