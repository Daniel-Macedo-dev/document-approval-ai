import uuid
from functools import partial
from typing import Annotated

from fastapi import APIRouter, Depends, Query
from fastapi.exceptions import RequestValidationError
from sqlmodel import col, func, select

from app.api.deps import CurrentUser, SessionDep, TokenDep, get_current_user, read_user
from app.api.refusal import REFUSALS, RefusalRoute, Refused
from app.api.routes.history import read_case_history
from app.decisions.approve import decide
from app.decisions.rules import only_sent_by, visible
from app.flow.confirm import confirm
from app.flow.tasks import queue_case
from app.flow.view import case_row, case_view, checks_of, supplier_names, with_erp
from app.models import Document, User, WorkCase
from app.schemas.cases import Case, CaseList, DecisionCreate, SheetColumnsUpdate
from app.schemas.errors import RefusalCode
from app.statuses import Action, CaseStatus, DocumentType

router = APIRouter(
    prefix="/cases",
    tags=["cases"],
    route_class=RefusalRoute,
    dependencies=[Depends(get_current_user)],
    responses=REFUSALS,
)

REFUSED = {
    RefusalCode.not_found: "There is no such case.",
    RefusalCode.not_allowed: "You cannot take this decision on this case.",
    RefusalCode.wrong_status: "This case is not waiting for this decision.",
    RefusalCode.own_document: "Nobody approves a document they sent.",
    RefusalCode.above_limit: "The total is above the approval limit.",
    RefusalCode.data_changed: "The data changed. Look at the case again.",
    RefusalCode.erp_unavailable: "The ERP does not answer. Try again later.",
}


@router.get("")
def read_cases(
    session: SessionDep,
    user: CurrentUser,
    status: Annotated[list[CaseStatus] | None, Query()] = None,
    type: DocumentType | None = None,
    page: Annotated[int, Query(ge=1)] = 1,
    page_size: Annotated[int, Query(ge=1, le=100)] = 25,
) -> CaseList:
    """
    List cases, newest first.
    """
    query = (
        select(WorkCase, Document, User)
        .join(Document, col(Document.id) == col(WorkCase.document_id))
        .join(User, col(User.id) == col(Document.uploaded_by))
    )
    if sender := only_sent_by(user):
        query = query.where(Document.uploaded_by == sender)
    if status:
        query = query.where(col(WorkCase.status).in_(status))
    if type:
        query = query.where(Document.type == type)
    total = session.exec(select(func.count()).select_from(query.subquery())).one()
    rows = session.exec(
        query.order_by(col(Document.received_at).desc(), col(WorkCase.id))
        .offset((page - 1) * page_size)
        .limit(page_size)
    ).all()
    checks = checks_of(session, [case for case, _, _ in rows])
    names = supplier_names(
        {case.supplier_cnpj for case, _, _ in rows if case.supplier_cnpj}
    )
    return CaseList(
        items=[
            case_row(
                case, document, sender, checks.get(case.current_run_id, []), names, user
            )
            for case, document, sender in rows
        ],
        total=total,
        page=page,
        page_size=page_size,
    )


@router.get("/{id}")
def read_case(id: uuid.UUID, session: SessionDep, user: CurrentUser) -> Case:
    """
    Get one case with everything the screen shows.
    """
    case = session.get(WorkCase, id)
    if not case or not visible(user, session.get_one(Document, case.document_id)):
        raise Refused(RefusalCode.not_found, "There is no such case.")
    return with_erp(case_view(session, case, user))


@router.post("/{id}/decisions")
def decide_case(
    id: uuid.UUID,
    body: DecisionCreate,
    session: SessionDep,
    user: CurrentUser,
    token: TokenDep,
) -> Case:
    """
    Record a decision about a case.
    """
    if body.action != Action.approve and not (body.reason or "").strip():
        # Not in the schema: whether it is needed depends on the action
        raise RequestValidationError(
            [{"type": "missing", "loc": ("body", "reason"), "msg": "Field required"}]
        )
    if code := decide(session, partial(read_user, session, token), id, body):
        raise Refused(code, REFUSED[code])
    queue_case(id)  # if this is lost, the periodic job queues it
    return with_erp(case_view(session, session.get_one(WorkCase, id), user))


# On this router, not included from one of its own: the table of permissions finds
# a route by its path with the prefix of its router
router.add_api_route("/{id}/history", read_case_history, methods=["GET"])


@router.put("/{id}/sheet-columns")
def update_sheet_columns(
    id: uuid.UUID,
    body: SheetColumnsUpdate,
    session: SessionDep,
    user: CurrentUser,
    token: TokenDep,
) -> Case:
    """
    Confirm, as the reviewer, the proposed columns of a delivery sheet that waits
    for review, and run its checks again.
    """
    if refused := confirm(session, partial(read_user, session, token), id, body):
        raise Refused(*refused)
    queue_case(id)  # if this is lost, the periodic job queues it
    return with_erp(case_view(session, session.get_one(WorkCase, id), user))
