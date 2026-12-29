from decimal import Decimal

from pydantic import BaseModel, Field

from app.schemas.cases import Passage
from app.schemas.common import Money


class PolicyLimitPublic(BaseModel):
    code: str
    value: Money
    passage: Passage


class PolicyLimitUpdate(BaseModel):
    code: str
    value: Decimal
    sentence: str = Field(
        description="The new text of the policy. It must contain the value."
    )
