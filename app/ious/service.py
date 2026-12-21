import uuid
from datetime import date
from decimal import Decimal

from sqlalchemy.exc import IntegrityError

from app.ious.models import IouItem, IouPerson
from app.ious.repository import IouRepository
from app.ious.schemas import (
    ItemCreate,
    ItemOut,
    ItemUpdate,
    PersonCreate,
    PersonDetailOut,
    PersonOut,
    PersonUpdate,
    RepaymentCreate,
    RepaymentOut,
    SummaryOut,
)
from app.payment_methods.repository import PaymentMethodRepository
from app.savings.repository import SavingsRepository
from app.shared.enums import IouDirection

ZERO = Decimal("0.00")


class PersonNotFound(Exception):
    pass


class ItemNotFound(Exception):
    pass


class RepaymentNotFound(Exception):
    pass


class DuplicatePerson(Exception):
    pass


class InvalidIou(Exception):
    """Business-rule violation; maps to 422."""


# --- presentation ---


def item_out(item: IouItem) -> ItemOut:
    return ItemOut(
        id=item.id,
        person_id=item.person_id,
        direction=item.direction,
        title=item.title,
        amount=item.amount,
        repaid=item.repaid,
        remaining=item.remaining,
        settled=item.settled,
        happened_on=item.happened_on,
        due_on=item.due_on,
        payment_method_id=item.payment_method_id,
        destination=item.destination,
        savings_pot_id=item.savings_pot_id,
        repayments=[RepaymentOut(id=r.id, amount=r.amount, paid_on=r.paid_on, note=r.note) for r in item.repayments],
    )


def _person_fields(person: IouPerson) -> dict:
    open_items = [i for i in person.items if not i.settled]
    you_get = sum((i.remaining for i in open_items if i.direction == IouDirection.they_owe), ZERO)
    you_give = sum((i.remaining for i in open_items if i.direction == IouDirection.i_owe), ZERO)
    dues = [i.due_on for i in open_items if i.due_on is not None]
    return {
        "id": person.id,
        "name": person.name,
        "note": person.note,
        "you_get": you_get,
        "you_give": you_give,
        "net": you_get - you_give,
        "open_items": len(open_items),
        "next_due_on": min(dues) if dues else None,
    }


def person_out(person: IouPerson) -> PersonOut:
    return PersonOut(**_person_fields(person))


def _item_order(item: IouItem):
    return (item.due_on is None, item.due_on or date.max, -item.happened_on.toordinal(), -item.created_at.timestamp())


def person_detail(person: IouPerson) -> PersonDetailOut:
    open_items = sorted((i for i in person.items if not i.settled), key=_item_order)
    settled = sorted(
        (i for i in person.items if i.settled), key=lambda i: (-i.happened_on.toordinal(), -i.created_at.timestamp())
    )
    return PersonDetailOut(**_person_fields(person), items=[item_out(i) for i in [*open_items, *settled]])


# --- people ---


def list_people(repo: IouRepository) -> list[PersonOut]:
    people = [person_out(p) for p in repo.list_people()]
    return sorted(people, key=lambda p: (-abs(p.net), p.name.lower()))


def get_person(repo: IouRepository, person_id: uuid.UUID) -> IouPerson:
    person = repo.get_person(person_id)
    if person is None:
        raise PersonNotFound
    return person


def get_person_detail(repo: IouRepository, person_id: uuid.UUID) -> PersonDetailOut:
    return person_detail(get_person(repo, person_id))


def create_person(repo: IouRepository, data: PersonCreate) -> PersonOut:
    if repo.find_person_by_name(data.name) is not None:
        raise DuplicatePerson
    try:
        return person_out(repo.add_person(data.name, data.note))
    except IntegrityError:  # a double submit won the race on the unique name
        raise DuplicatePerson from None


def update_person(repo: IouRepository, person_id: uuid.UUID, data: PersonUpdate) -> PersonOut:
    person = get_person(repo, person_id)
    changes = data.model_dump(exclude_unset=True)
    if "name" in changes:
        clash = repo.find_person_by_name(changes["name"])
        if clash is not None and clash.id != person.id:
            raise DuplicatePerson
    try:
        repo.update_person(person, changes)
    except IntegrityError:
        raise DuplicatePerson from None
    return person_out(person)


def delete_person(repo: IouRepository, pots: SavingsRepository, person_id: uuid.UUID) -> int:
    person = get_person(repo, person_id)
    # repaid money already sits in the pot: keep those entries as manual ones
    pots.detach_entries_for_repayments([r.id for i in person.items for r in i.repayments])
    return repo.delete_person(person)


# --- items ---


def _check_method(methods: PaymentMethodRepository, method_id: uuid.UUID | None) -> None:
    if method_id is not None and methods.get(method_id) is None:
        raise InvalidIou("Unknown payment method")


def _check_pot(
    pots: SavingsRepository, pot_id: uuid.UUID | None, direction: IouDirection, current: uuid.UUID | None = None
) -> None:
    if pot_id is None:
        return
    pot = pots.get_pot(pot_id)
    if pot is None:
        raise InvalidIou("Unknown savings pot")
    if pot.archived_at is not None and pot_id != current:  # an item already linked keeps its pot
        raise InvalidIou("That savings pot is archived")
    if direction != IouDirection.they_owe:
        raise InvalidIou("Only an item you are collecting can go to a savings pot")


def create_item(
    repo: IouRepository, methods: PaymentMethodRepository, pots: SavingsRepository, data: ItemCreate
) -> ItemOut:
    _check_method(methods, data.payment_method_id)
    _check_pot(pots, data.savings_pot_id, data.direction)
    if data.person_id is not None:
        person = get_person(repo, data.person_id)
    else:
        assert data.person_name is not None
        person = repo.find_person_by_name(data.person_name)
        if person is None:
            try:
                person = repo.add_person(data.person_name, None)
            except IntegrityError:  # a double submit created them first: use that person
                person = repo.find_person_by_name(data.person_name)
                if person is None:
                    raise
    item = repo.add_item(
        person,
        direction=data.direction,
        title=data.title,
        amount=data.amount,
        happened_on=data.happened_on,
        due_on=data.due_on,
        payment_method_id=data.payment_method_id,
        destination=data.destination,
        savings_pot_id=data.savings_pot_id,
    )
    return item_out(item)


def get_item(repo: IouRepository, item_id: uuid.UUID, lock: bool = False) -> IouItem:
    item = repo.get_item(item_id, lock=lock)
    if item is None:
        raise ItemNotFound
    return item


def update_item(
    repo: IouRepository, methods: PaymentMethodRepository, pots: SavingsRepository, item_id: uuid.UUID, data: ItemUpdate
) -> ItemOut:
    item = get_item(repo, item_id)
    changes = data.model_dump(exclude_unset=True)
    _check_method(methods, changes.get("payment_method_id"))
    _check_pot(
        pots,
        changes.get("savings_pot_id", item.savings_pot_id),
        changes.get("direction", item.direction),
        current=item.savings_pot_id,
    )
    if "amount" in changes and changes["amount"] < item.repaid:
        raise InvalidIou("Amount cannot be less than what has already been paid back")
    repo.update_item(item, changes)
    return item_out(item)


def delete_item(repo: IouRepository, pots: SavingsRepository, item_id: uuid.UUID) -> None:
    item = get_item(repo, item_id)
    pots.detach_entries_for_repayments([r.id for r in item.repayments])
    repo.delete_item(item)


# --- repayments ---


def add_repayment(
    repo: IouRepository, pots: SavingsRepository, item_id: uuid.UUID, data: RepaymentCreate
) -> ItemOut:
    item = get_item(repo, item_id, lock=True)  # a double tap waits here, then sees the lower remaining
    if item.settled:
        raise InvalidIou("This item is already settled")
    if data.amount > item.remaining:
        raise InvalidIou("Repayment is more than what remains")
    repayment = repo.add_repayment(item, data.amount, data.paid_on, data.note)
    if data.to_pot and item.savings_pot_id is not None:  # same unit of work: both rows commit or neither does
        note = f"{item.person.name} paid back · {item.title}"[:200]
        pots.add_entry(item.savings_pot_id, data.amount, data.paid_on, note, iou_repayment_id=repayment.id)
    return item_out(item)


def delete_repayment(repo: IouRepository, pots: SavingsRepository, repayment_id: uuid.UUID) -> ItemOut:
    repayment = repo.get_repayment(repayment_id)
    if repayment is None:
        raise RepaymentNotFound
    pots.delete_entries_for_repayment(repayment.id)
    return item_out(repo.delete_repayment(repayment))


# --- summary ---


def summary(repo: IouRepository) -> SummaryOut:
    people = [person_out(p) for p in repo.list_people()]
    return SummaryOut(
        you_get=sum((p.you_get for p in people), ZERO), you_give=sum((p.you_give for p in people), ZERO)
    )
