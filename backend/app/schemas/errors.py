from enum import StrEnum, auto

from pydantic import BaseModel


class RefusalCode(StrEnum):
    """Why a logged-in person was refused. The screen can translate each code."""

    not_allowed = auto()
    above_limit = auto()
    own_document = auto()
    data_changed = auto()
    wrong_status = auto()
    unsafe_file = auto()
    not_found = auto()
    has_history = auto()
    erp_unavailable = auto()
    not_implemented = auto()


class Refusal(BaseModel):
    code: RefusalCode
    detail: str


class LoginProblem(BaseModel):
    """The body of a 401: there is no login that is accepted."""

    detail: str
