from fastapi import APIRouter, Depends

from app.api.deps import get_current_user
from app.api.refusal import REFUSALS, RefusalRoute, not_built
from app.schemas.metrics import Metrics

router = APIRouter(
    prefix="/metrics",
    tags=["metrics"],
    route_class=RefusalRoute,
    dependencies=[Depends(get_current_user)],
    responses=REFUSALS,
)


@router.get("")
def read_metrics() -> Metrics:
    """
    Get the numbers about cases, model calls and evaluations.
    """
    not_built()
