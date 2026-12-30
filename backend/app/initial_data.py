import logging
import re
from decimal import Decimal
from pathlib import Path

from sqlmodel import Session, select

from app.api.routes.policy import NUMBER, _written
from app.core.db import engine, init_db
from app.models import Policy, PolicyLimit, PolicyPassage
from app.policies import _in_force

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)

POLICIES_DIR = Path(__file__).parents[2] / "docs" / "policies"
PASSAGE = re.compile(r"(\d+\.\d+) (.+)")
# The table of limits of docs/RULES.md: code, value, policy and section
LIMITS = (
    ("UNIT_PRICE_TOLERANCE", "0.00", "POL-03", "2.1"),
    ("QUANTITY_TOLERANCE", "0", "POL-04", "2.1"),
    ("DUE_DATE_EARLY_TOLERANCE", "0", "POL-05", "2.2"),
    ("MAX_ITEMS_PER_DOCUMENT", "40", "POL-05", "3.2"),
    ("LINE_ROUNDING_TOLERANCE", "0.01", "POL-07", "2.1"),
    ("TOTAL_TOLERANCE_PERCENT", "2", "POL-07", "3.2"),
    ("APPROVAL_LIMIT_LEVEL_1", "10000.00", "POL-08", "2.1"),
    ("APPROVAL_LIMIT_LEVEL_2", "50000.00", "POL-08", "2.2"),
)


def load_policies(session: Session) -> None:
    """Adds the policies and limits that are missing. Changes none that exist.

    Raises, and commits nothing, when the sentence in force of a missing limit
    does not hold its starting value.
    """
    for path in sorted(POLICIES_DIR.glob("POL-*.md")):
        heading, version, *lines = path.read_text(encoding="utf-8").splitlines()
        code, title = heading.removeprefix("# ").split(" — ", 1)
        if session.exec(select(Policy).where(Policy.code == code)).first():
            continue
        policy = Policy(code=code, version=version.split()[1], title=title)
        session.add(policy)
        session.flush()  # without relationships, the insert order is ours to keep
        for line in lines:
            if passage := PASSAGE.fullmatch(line.strip()):
                session.add(
                    PolicyPassage(
                        policy_id=policy.id, section=passage[1], text=passage[2]
                    )
                )

    in_force = {policy.code: policy.id for policy in _in_force(session)}
    for limit, value, code, section in LIMITS:
        if session.get(PolicyLimit, limit):
            continue
        found = session.exec(
            select(PolicyPassage).where(
                PolicyPassage.policy_id == in_force[code],
                PolicyPassage.section == section,
            )
        ).first()
        written = _written(limit, Decimal(value))
        # A limit is never added beside a sentence that says something else
        if found is None or written not in NUMBER.findall(found.text):
            raise RuntimeError(
                f"Limit {limit} is missing and was not added: section {section} of "
                f"policy {code} in force does not hold its starting value {written}"
            )
        session.add(PolicyLimit(code=limit, value=Decimal(value), passage_id=found.id))
    session.commit()


def init() -> None:
    with Session(engine) as session:
        init_db(session)
        load_policies(session)


def main() -> None:
    logger.info("Creating initial data")
    init()
    logger.info("Initial data created")


if __name__ == "__main__":
    main()
