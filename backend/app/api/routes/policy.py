import re
from decimal import Decimal

from fastapi import APIRouter, Depends, HTTPException
from sqlmodel import col, select

from app.api.deps import SessionDep, get_current_user
from app.api.refusal import REFUSALS, RefusalRoute, Refused
from app.models import Policy, PolicyLimit, PolicyPassage
from app.schemas.cases import Passage
from app.schemas.errors import Refusal, RefusalCode
from app.schemas.policy import PolicyLimitPublic, PolicyLimitUpdate

# Limits in reais are written with cents, the others as short as they can be
MONEY_LIMITS = {
    "UNIT_PRICE_TOLERANCE",
    "LINE_ROUNDING_TOLERANCE",
    "APPROVAL_LIMIT_LEVEL_1",
    "APPROVAL_LIMIT_LEVEL_2",
}
WHOLE_LIMITS = {
    "QUANTITY_TOLERANCE",
    "DUE_DATE_EARLY_TOLERANCE",
    "MAX_ITEMS_PER_DOCUMENT",
}
NUMBER = re.compile(r"\d+(?:[.,]\d+)*")  # a whole number as a sentence writes it
CENT = Decimal("0.01")
TOO_BIG = Decimal("1e12")  # the column is Numeric(14, 2)

router = APIRouter(
    prefix="/policy-limits",
    tags=["policy"],
    route_class=RefusalRoute,
    dependencies=[Depends(get_current_user)],
    responses={
        401: REFUSALS[401],
        403: REFUSALS[403],
        404: {"model": Refusal, "description": "No such limit"},
    },
)


def _public(
    limit: PolicyLimit, passage: PolicyPassage, policy: Policy
) -> PolicyLimitPublic:
    return PolicyLimitPublic(
        code=limit.code,
        value=limit.value,
        passage=Passage(
            id=passage.id,
            policy_code=policy.code,
            section=passage.section,
            text=passage.text,
        ),
    )


def _written(code: str, value: Decimal) -> str:
    """The value as a policy writes it, in Brazilian format."""
    text = f"{value:,.2f}"
    if code not in MONEY_LIMITS:
        text = text.rstrip("0").rstrip(".")
    return text.translate(str.maketrans(",.", ".,"))


def _check_value(code: str, value: Decimal) -> Decimal:
    if not 0 <= value < TOO_BIG:
        problem = "The value must be zero or more, and below one trillion"
    elif value != value.quantize(CENT):
        problem = "The value has at most two decimal places"
    elif code in WHOLE_LIMITS and value != value.to_integral_value():
        problem = "This limit is a whole number"
    else:
        return value.copy_abs()  # no "-0"
    raise HTTPException(status_code=422, detail=problem)


@router.get("")
def read_limits(session: SessionDep) -> list[PolicyLimitPublic]:
    """
    List the limits of the policies.
    """
    rows = session.exec(
        select(PolicyLimit, PolicyPassage, Policy)
        .join(PolicyPassage, col(PolicyLimit.passage_id) == col(PolicyPassage.id))
        .join(Policy, col(PolicyPassage.policy_id) == col(Policy.id))
        .order_by(col(Policy.code), col(PolicyPassage.section))
    ).all()
    return [_public(*row) for row in rows]


@router.put("")
def update_limit(body: PolicyLimitUpdate, session: SessionDep) -> PolicyLimitPublic:
    """
    Change a limit together with the sentence of its policy.
    """
    # All the limits, locked in one order: two changes take turns
    limits = session.exec(
        select(PolicyLimit).order_by(col(PolicyLimit.code)).with_for_update()
    ).all()
    limit = next((row for row in limits if row.code == body.code), None)
    if limit is None:
        raise Refused(RefusalCode.not_found, "There is no limit with this code", 404)
    value = _check_value(limit.code, body.value)
    passage = session.get_one(PolicyPassage, limit.passage_id)
    policy = session.get_one(Policy, passage.policy_id)

    # The sentence must be the current one with only this value changed, spaces apart
    was, now = _written(limit.code, limit.value), _written(limit.code, value)
    sentence = NUMBER.sub(lambda n: now if n[0] == was else n[0], passage.text)
    if (
        was not in NUMBER.findall(passage.text)
        or body.sentence.split() != sentence.split()
    ):
        raise HTTPException(
            status_code=422,
            detail="The sentence must be the current one with only the value of "
            f"this limit changed, written as {now}",
        )
    if value == limit.value:  # sent twice: there is nothing left to change
        return _public(limit, passage, policy)

    major, minor = policy.version.split(".")
    version = f"{major}.{int(minor) + 1}"
    new_policy = Policy(code=policy.code, version=version, title=policy.title)
    session.add(new_policy)
    session.flush()  # without relationships, the insert order is ours to keep
    copies = {}
    for old in session.exec(
        select(PolicyPassage).where(PolicyPassage.policy_id == policy.id)
    ).all():
        copy = PolicyPassage(
            policy_id=new_policy.id, section=old.section, page=old.page, text=old.text
        )
        if old.id == passage.id:
            copy.text = sentence  # no vector until the next start makes it
        else:
            copy.vector = old.vector
        copies[old.id] = copy
    session.add_all(copies.values())
    session.flush()
    for row in limits:
        if row.passage_id in copies:
            row.passage_id = copies[row.passage_id].id
    limit.value = value
    answer = _public(limit, copies[passage.id], new_policy)
    session.commit()
    return answer
