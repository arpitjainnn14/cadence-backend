import uuid
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Response

from app.auth.deps import current_user
from app.ious import service
from app.ious.deps import get_iou_repo
from app.ious.repository import IouRepository
from app.ious.schemas import (
    ItemCreate,
    ItemOut,
    ItemUpdate,
    PersonCreate,
    PersonDeleted,
    PersonDetailOut,
    PersonOut,
    PersonUpdate,
    RepaymentCreate,
    SummaryOut,
)
from app.payment_methods.deps import get_payment_method_repo
from app.payment_methods.repository import PaymentMethodRepository
from app.savings.deps import get_savings_repo
from app.savings.repository import SavingsRepository

router = APIRouter(prefix="/api/ious", tags=["ious"], dependencies=[Depends(current_user)])

Repo = Annotated[IouRepository, Depends(get_iou_repo)]
Methods = Annotated[PaymentMethodRepository, Depends(get_payment_method_repo)]
Pots = Annotated[SavingsRepository, Depends(get_savings_repo)]


def _call(fn, *args):
    """Run a service function, mapping its domain errors to HTTP errors."""
    try:
        return fn(*args)
    except service.PersonNotFound:
        raise HTTPException(status_code=404, detail="Person not found") from None
    except service.ItemNotFound:
        raise HTTPException(status_code=404, detail="Item not found") from None
    except service.RepaymentNotFound:
        raise HTTPException(status_code=404, detail="Repayment not found") from None
    except service.DuplicatePerson:
        raise HTTPException(status_code=409, detail="Someone with that name already exists") from None
    except service.InvalidIou as e:
        raise HTTPException(status_code=422, detail=str(e)) from None


@router.get("/summary", response_model=SummaryOut)
def get_summary(repo: Repo) -> SummaryOut:
    return service.summary(repo)


@router.get("/people", response_model=list[PersonOut])
def list_people(repo: Repo) -> list[PersonOut]:
    return service.list_people(repo)


@router.post("/people", status_code=201, response_model=PersonOut)
def create_person(data: PersonCreate, repo: Repo) -> PersonOut:
    return _call(service.create_person, repo, data)


@router.get("/people/{person_id}", response_model=PersonDetailOut)
def get_person(person_id: uuid.UUID, repo: Repo) -> PersonDetailOut:
    return _call(service.get_person_detail, repo, person_id)


@router.patch("/people/{person_id}", response_model=PersonOut)
def update_person(person_id: uuid.UUID, data: PersonUpdate, repo: Repo) -> PersonOut:
    return _call(service.update_person, repo, person_id, data)


@router.delete("/people/{person_id}", response_model=PersonDeleted)
def delete_person(person_id: uuid.UUID, repo: Repo, pots: Pots) -> PersonDeleted:
    return PersonDeleted(deleted_items=_call(service.delete_person, repo, pots, person_id))


@router.post("/items", status_code=201, response_model=ItemOut)
def create_item(data: ItemCreate, repo: Repo, methods: Methods, pots: Pots) -> ItemOut:
    return _call(service.create_item, repo, methods, pots, data)


@router.patch("/items/{item_id}", response_model=ItemOut)
def update_item(item_id: uuid.UUID, data: ItemUpdate, repo: Repo, methods: Methods, pots: Pots) -> ItemOut:
    return _call(service.update_item, repo, methods, pots, item_id, data)


@router.delete("/items/{item_id}", status_code=204)
def delete_item(item_id: uuid.UUID, repo: Repo, pots: Pots) -> Response:
    _call(service.delete_item, repo, pots, item_id)
    return Response(status_code=204)


@router.post("/items/{item_id}/repayments", status_code=201, response_model=ItemOut)
def add_repayment(item_id: uuid.UUID, data: RepaymentCreate, repo: Repo, pots: Pots) -> ItemOut:
    return _call(service.add_repayment, repo, pots, item_id, data)


@router.delete("/repayments/{repayment_id}", response_model=ItemOut)
def delete_repayment(repayment_id: uuid.UUID, repo: Repo, pots: Pots) -> ItemOut:
    return _call(service.delete_repayment, repo, pots, repayment_id)
