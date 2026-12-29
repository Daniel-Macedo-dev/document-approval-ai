# ruff: noqa: ARG001  (the arguments are the contract; nothing reads them yet)
from fastapi import APIRouter, Depends

from app.api.deps import get_current_user
from app.api.refusal import REFUSALS, RefusalRoute, not_built
from app.schemas.policy import PolicyLimitPublic, PolicyLimitUpdate

router = APIRouter(
    prefix="/policy-limits",
    tags=["policy"],
    route_class=RefusalRoute,
    dependencies=[Depends(get_current_user)],
    responses=REFUSALS,
)


@router.get("")
def read_limits() -> list[PolicyLimitPublic]:
    """
    List the limits of the policies.
    """
    not_built()


@router.put("")
def update_limit(body: PolicyLimitUpdate) -> PolicyLimitPublic:
    """
    Change a limit together with the sentence of its policy.
    """
    not_built()
