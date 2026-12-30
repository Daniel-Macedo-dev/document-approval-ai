"""What happened to one case: arrival, status, decisions and refused attempts."""

import uuid
from datetime import UTC, datetime

from sqlalchemy import Text, cast, func
from sqlmodel import Session, col, select

from app.history import manager
from app.models import Decision, DeniedAttempt, User
from app.schemas.cases import HistoryEntry
from app.statuses import Action


def _entry(
    event: str,
    at: datetime,
    user: User | None,
    actor: str = "person",
    **values: str | None,
) -> HistoryEntry:
    empty = dict.fromkeys(["from", "to", "action", "reason"])
    # Never the e-mail: a person without a name is shown with none
    person = (user.full_name or None) if user else None
    return HistoryEntry.model_validate(
        {**empty, "event": event, "at": at, "person": person, "actor": actor, **values}
    )


def _actor(actor_id: str | None) -> str:
    if actor_id is None:  # written outside the application
        return "unknown"
    return "platform" if actor_id == "platform" else "person"


def _status_entries(session: Session, case_id: uuid.UUID) -> list[HistoryEntry]:
    """The arrival and the changes of status, from the record of changes."""
    activity, transaction = manager.activity_cls, manager.transaction_cls
    # An insert has the row in changed_data, an update in old_data
    row_id = func.coalesce(
        activity.old_data["id"].astext, activity.changed_data["id"].astext
    )
    lines = session.exec(
        select(activity, transaction.actor_id, User)
        .outerjoin(transaction, activity.transaction_id == transaction.id)
        .outerjoin(User, cast(col(User.id), Text) == transaction.actor_id)
        .where(activity.table_name == "work_case", row_id == str(case_id))
        .order_by(activity.id)
    )
    entries = []
    for line, actor_id, user in lines:
        status = line.changed_data.get("status")
        if status is None:  # the status did not change
            continue
        entries.append(
            _entry(
                "received" if line.verb == "insert" else "status_changed",
                line.issued_at.replace(tzinfo=UTC),  # stored as naive UTC
                user,
                _actor(actor_id),
                **{"from": line.old_data.get("status"), "to": status},
            )
        )
    return entries


def case_history(session: Session, case_id: uuid.UUID) -> list[HistoryEntry]:
    """Oldest first."""
    entries = _status_entries(session, case_id)
    for decision, user in session.exec(
        select(Decision, User).join(User).where(Decision.case_id == case_id)
    ):
        entries.append(
            _entry(
                "decision",
                decision.decided_at,
                user,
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
            _entry("denied", denied.at, user, action=action, reason=denied.reason)
        )
    return sorted(entries, key=lambda entry: entry.at)
