"""The one shape of "you may not do this": {"code": ..., "detail": ...}."""

from collections.abc import Callable, Coroutine
from typing import Any, NoReturn

from fastapi import HTTPException, Request, Response
from fastapi.responses import JSONResponse
from fastapi.routing import APIRoute

from app.schemas.errors import LoginProblem, Refusal, RefusalCode

# For the OpenAPI description of the routes, so that the web client has the types
REFUSALS: dict[int | str, dict[str, Any]] = {
    401: {"model": LoginProblem, "description": "No accepted login"},
    403: {"model": Refusal, "description": "Refused"},
    501: {"model": Refusal, "description": "Not built yet"},
}


class Refused(HTTPException):
    def __init__(self, code: RefusalCode, detail: str, status_code: int = 403) -> None:
        super().__init__(status_code=status_code, detail=detail)
        self.code = code


class RefusalRoute(APIRoute):
    """Answers a Refused, also one raised by a dependency, with its code."""

    def get_route_handler(
        self,
    ) -> Callable[[Request], Coroutine[Any, Any, Response]]:
        handler = super().get_route_handler()

        async def handle(request: Request) -> Response:
            try:
                return await handler(request)
            except Refused as refused:
                body = Refusal(code=refused.code, detail=refused.detail)
                return JSONResponse(body.model_dump(mode="json"), refused.status_code)

        return handle


def not_built() -> NoReturn:
    raise Refused(RefusalCode.not_implemented, "This feature is not built yet.", 501)
