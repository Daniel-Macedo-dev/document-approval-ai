# ruff: noqa: ARG001  (the arguments are the contract; nothing reads them yet)
import uuid
from typing import Annotated

from fastapi import APIRouter, Depends, Query

from app.api.deps import get_current_user
from app.api.refusal import REFUSALS, RefusalRoute, not_built
from app.schemas.cases import (
    Case,
    CaseList,
    DecisionCreate,
    HistoryEntry,
    SheetColumnsUpdate,
)
from app.statuses import CaseStatus, DocumentType

router = APIRouter(
    prefix="/cases",
    tags=["cases"],
    route_class=RefusalRoute,
    dependencies=[Depends(get_current_user)],
    responses=REFUSALS,
)


@router.get("")
def read_cases(
    status: Annotated[list[CaseStatus] | None, Query()] = None,
    type: DocumentType | None = None,
    page: Annotated[int, Query(ge=1)] = 1,
    page_size: Annotated[int, Query(ge=1, le=100)] = 25,
) -> CaseList:
    """
    List cases, newest first.
    """
    not_built()


@router.get("/{id}")
def read_case(id: uuid.UUID) -> Case:
    """
    Get one case with everything the screen shows.
    """
    not_built()


@router.post("/{id}/decisions")
def decide_case(id: uuid.UUID, body: DecisionCreate) -> Case:
    """
    Record a decision about a case.
    """
    not_built()


@router.get("/{id}/history")
def read_case_history(id: uuid.UUID) -> list[HistoryEntry]:
    """
    Get what happened to a case, oldest first.
    """
    not_built()


@router.put("/{id}/sheet-columns")
def update_sheet_columns(id: uuid.UUID, body: SheetColumnsUpdate) -> Case:
    """
    Say where the lines of a sheet are. Later: only the reviewer, and only for a
    delivery sheet in waiting_review.
    """
    not_built()
