"""The history of a case. app/api/routes/cases.py adds it to its router."""

import uuid

from app.api.deps import CurrentUser, SessionDep
from app.api.refusal import Refused
from app.decisions.rules import visible
from app.history.case import case_history
from app.models import Document, WorkCase
from app.schemas.cases import HistoryEntry
from app.schemas.errors import RefusalCode


def read_case_history(
    id: uuid.UUID, session: SessionDep, user: CurrentUser
) -> list[HistoryEntry]:
    """
    Get what happened to a case, oldest first.
    """
    case = session.get(WorkCase, id)
    if not case or not visible(user, session.get_one(Document, case.document_id)):
        raise Refused(RefusalCode.not_found, "There is no such case.")
    return case_history(session, id)
