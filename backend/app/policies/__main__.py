"""Makes the missing vectors of the policy passages: python -m app.policies."""

import logging

from sqlmodel import Session

from app.core.db import engine
from app.policies import SearchUnavailable, make_vectors

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)


def main() -> None:
    try:
        with Session(engine) as session:
            made = make_vectors(session)
    except SearchUnavailable as error:
        # The application still starts, and the search says it is unavailable
        logger.warning(
            "Not all policy vectors were made, those already made are kept: %s (%r)",
            error,
            error.__cause__,
        )
        return
    logger.info("Made %d policy vectors", made)


if __name__ == "__main__":
    main()
