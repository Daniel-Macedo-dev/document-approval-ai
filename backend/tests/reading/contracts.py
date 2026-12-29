"""The committed contracts, and what a model that reads one right answers."""

from pathlib import Path

from app.statuses import DocumentType, FieldState
from app.truth import FIELD_NAMES, TruthFile

CONTRACTS = Path(__file__).parents[3] / "data" / "contracts"
HEADER = FIELD_NAMES[DocumentType.contract].header
READ = ("number", "supplier_name", "supplier_cnpj", "recipient_cnpj")  # so far
LATER = tuple(name for name in HEADER if name not in READ)
_LINE = ("item", "description", "unit_price")  # those the model is asked for


def truth(name: str) -> TruthFile:
    content = (CONTRACTS / "truth" / f"{name}.json").read_bytes()
    return TruthFile.model_validate_json(content)


def names() -> list[str]:
    """The contracts, without the amendments."""
    every = sorted(path.stem for path in (CONTRACTS / "truth").glob("*.json"))
    return [name for name in every if truth(name).type == DocumentType.contract]


def pdf(name: str) -> bytes:
    return (CONTRACTS / "pdf" / f"{name}.pdf").read_bytes()


def truth_answer(name: str) -> dict[str, object]:
    printed = {key: field.original_text for key, field in truth(name).fields.items()}
    numbers = sorted({int(k.split(".")[1]) for k in printed if k.startswith("lines.")})
    answer: dict[str, object] = {n: printed.get(n) for n in HEADER}
    answer["lines"] = [
        {n: printed.get(f"lines.{i}.{n}") for n in _LINE} for i in numbers
    ]
    return answer


def expected(name: str) -> dict[str, tuple[FieldState, str | None, int | None]]:
    """State, value and page of each field read, as the truth file has them."""
    fields = truth(name).fields
    return {
        n: (FieldState.found, fields[n].value, fields[n].page)
        if n in fields
        else (FieldState.missing, None, None)
        for n in READ
    }
