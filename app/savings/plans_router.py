import uuid
from datetime import date
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Response

from app.auth.deps import current_user
from app.core.db import DbSession
from app.ious.repository import IouRepository
from app.payment_methods.repository import PaymentMethodRepository
from app.savings import plans_service as service
from app.savings.plans_repository import PlanRepository
from app.savings.plans_schemas import DoneIn, LineIn, PlanCreate, PlanOut, PlanUpdate
from app.savings.repository import SavingsRepository

router = APIRouter(prefix="/api/plans", tags=["plans"], dependencies=[Depends(current_user)])


def get_repos(db: DbSession) -> service.Repos:
    return service.Repos(
        plans=PlanRepository(db), methods=PaymentMethodRepository(db), pots=SavingsRepository(db), ious=IouRepository(db)
    )


R = Annotated[service.Repos, Depends(get_repos)]


def _call(fn, *args):
    """Run a service function, mapping its domain errors to HTTP errors."""
    try:
        return fn(*args)
    except service.PlanNotFound:
        raise HTTPException(status_code=404, detail="Plan not found") from None
    except service.LineNotFound:
        raise HTTPException(status_code=404, detail="Line not found") from None
    except service.PlanConflict as e:
        raise HTTPException(status_code=409, detail=str(e)) from None
    except service.InvalidPlan as e:
        raise HTTPException(status_code=422, detail=str(e)) from None


@router.get("", response_model=list[PlanOut])
def list_plans(r: R, open: bool | None = None) -> list[PlanOut]:
    return service.list_plans(r, open)


@router.post("", status_code=201, response_model=PlanOut)
def create_plan(data: PlanCreate, r: R) -> PlanOut:
    return _call(service.create_plan, r, data)


# Fixed paths first so "lines" is never read as a plan id.
@router.post("/lines/{line_id}/done", response_model=PlanOut)
def mark_done(line_id: uuid.UUID, data: DoneIn, r: R) -> PlanOut:
    return _call(service.mark_done, r, line_id, data.on)


@router.delete("/lines/{line_id}/done", response_model=PlanOut)
def undo_done(line_id: uuid.UUID, r: R) -> PlanOut:
    return _call(service.undo_done, r, line_id)


@router.patch("/{plan_id}", response_model=PlanOut)
def update_plan(plan_id: uuid.UUID, data: PlanUpdate, r: R) -> PlanOut:
    return _call(service.update_plan, r, plan_id, data)


@router.put("/{plan_id}/lines", response_model=PlanOut)
def replace_lines(plan_id: uuid.UUID, lines: list[LineIn], r: R) -> PlanOut:
    return _call(service.replace_lines, r, plan_id, lines)


@router.delete("/{plan_id}", status_code=204)
def delete_plan(plan_id: uuid.UUID, r: R) -> Response:
    _call(service.delete_plan, r, plan_id)
    return Response(status_code=204)
