import datetime as dt

from pydantic import BaseModel, ConfigDict, Field

from app.schemas.common import Money
from app.statuses import CaseStatus


class Period(BaseModel):
    model_config = ConfigDict(validate_by_name=True, serialize_by_alias=True)

    from_date: dt.date = Field(alias="from")
    to_date: dt.date = Field(alias="to")


class Latency(BaseModel):
    """In milliseconds. Empty when there was no call."""

    median: float | None
    p95: float | None = Field(description="The slowest 5% take this long or more")


class CallStats(BaseModel):
    number: int
    tokens_in: int
    tokens_out: int
    cost: Money
    latency_ms: Latency


class StepStats(CallStats):
    step: str


class DayStats(CallStats):
    day: dt.date


class ModelCallStats(BaseModel):
    total: CallStats
    by_step: list[StepStats]
    by_day: list[DayStats]


class Evaluation(BaseModel):
    name: str
    model: str
    date: dt.date
    documents: int
    measures: dict[str, float]  # name of the measure to its value


class Metrics(BaseModel):
    period: Period
    cases: dict[CaseStatus, int]
    model_calls: ModelCallStats
    evaluations: list[Evaluation]
