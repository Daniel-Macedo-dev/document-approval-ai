"""The explanation of a case and the guard it must pass (docs/EXPLANATION.md)."""

from app.explanation.code import by_code, explain
from app.explanation.guard import Refusal, refusals

__all__ = ["Refusal", "by_code", "explain", "refusals"]
