from fastapi import APIRouter

from app.api.routes import cases, documents, login, metrics, policy, users, utils

api_router = APIRouter()
api_router.include_router(login.router)
api_router.include_router(users.router)
api_router.include_router(utils.router)
api_router.include_router(documents.router)
api_router.include_router(cases.router)
api_router.include_router(metrics.router)
api_router.include_router(policy.router)
