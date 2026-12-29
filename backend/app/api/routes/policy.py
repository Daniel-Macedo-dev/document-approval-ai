# ruff: noqa: ARG001  (the arguments are the contract; nothing reads them yet)
from fastapi import APIRouter, Depends
from sqlmodel import col, select

from app.api.deps import SessionDep, get_current_user
from app.api.refusal import REFUSALS, RefusalRoute, not_built
from app.models import Policy, PolicyLimit, PolicyPassage
from app.schemas.cases import Passage
from app.schemas.policy import PolicyLimitPublic, PolicyLimitUpdate

router = APIRouter(
    prefix="/policy-limits",
    tags=["policy"],
    route_class=RefusalRoute,
    dependencies=[Depends(get_current_user)],
    responses=REFUSALS,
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
def update_limit(body: PolicyLimitUpdate) -> PolicyLimitPublic:
    """
    Change a limit together with the sentence of its policy.
    """
    not_built()
