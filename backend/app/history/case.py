"""What happened to one case: its decisions and its refused attempts."""

import uuid
from datetime import datetime

from sqlmodel import Session, select

from app.models import Decision, DeniedAttempt, User
from app.schemas.cases import HistoryEntry
from app.statuses import Action


def _entry(
    event: str, at: datetime, person: str | None, **values: str | None
) -> HistoryEntry:
    empty = dict.fromkeys(["from", "to", "action", "reason"])
    return HistoryEntry.model_validate(
        {**empty, "event": event, "at": at, "person": person, **values}
    )


def _name(user: User) -> str:
    return user.full_name or user.email


def case_history(session: Session, case_id: uuid.UUID) -> list[HistoryEntry]:
    """Oldest first."""
    entries: list[HistoryEntry] = []
    for decision, user in session.exec(
        select(Decision, User).join(User).where(Decision.case_id == case_id)
    ):
        entries.append(
            _entry(
                "decision",
                decision.decided_at,
                _name(user),
                action=decision.action,
                reason=decision.reason,
            )
        )
    for denied, user in session.exec(
        select(DeniedAttempt, User).join(User).where(DeniedAttempt.case_id == case_id)
    ):
        # The table of permissions stores the route, which is not one of the actions
        action = denied.action if denied.action in Action else None
        entries.append(
            _entry(
                "denied", denied.at, _name(user), action=action, reason=denied.reason
            )
        )
    return sorted(entries, key=lambda entry: entry.at)
