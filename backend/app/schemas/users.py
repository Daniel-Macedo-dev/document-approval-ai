from typing import Literal

from sqlmodel import SQLModel

from app import models
from app.statuses import Role


class UserPublic(models.UserPublic):
    role: Role
    approval_level: Literal[1, 2] | None


class UsersPublic(SQLModel):
    data: list[UserPublic]
    count: int
