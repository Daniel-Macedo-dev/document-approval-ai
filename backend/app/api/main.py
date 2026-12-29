from fastapi import APIRouter, Depends

from app.api.permissions import check_permission
from app.api.routes import cases, documents, login, metrics, policy, users, utils


def join(*routers: APIRouter) -> APIRouter:
    """The routers as one, every route of them behind the table of permissions."""
    joined = APIRouter()
    for router in routers:
        joined.include_router(router, dependencies=[Depends(check_permission)])
    return joined


api_router = join(
    login.router,
    users.router,
    utils.router,
    documents.router,
    cases.router,
    metrics.router,
    policy.router,
)
