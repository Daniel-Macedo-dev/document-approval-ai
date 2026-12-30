"""The approved contract CT-031, which tests/path.spec.ts needs.

The product reads contracts now, but that test sends and approves only invoices.
Without this price no invoice of the story can be approved, so it is stored
directly. scripts/check.sh pipes this file into the backend container, after the
database is set up. A second run adds nothing.
"""

from datetime import date
from decimal import Decimal

from sqlmodel import Session, select

from app.core.config import settings
from app.core.db import engine
from app.models import ContractTerm, Document, User, WorkCase
from app.statuses import CaseStatus, DocumentType

NUMBER = "CT-031"
SUPPLIER = "00000014000100"

with Session(engine) as session:
    stored = select(ContractTerm).where(ContractTerm.contract_number == NUMBER)
    if not session.exec(stored).first():
        owner = session.exec(
            select(User).where(User.email == settings.FIRST_SUPERUSER)
        ).one()
        document = Document(
            fingerprint="0" * 64,  # no file: nothing opens this one
            type=DocumentType.contract,
            file_name="contrato-ct-031.pdf",
            uploaded_by=owner.id,
            number=NUMBER,
            pages_received=3,
        )
        session.add(document)
        session.flush()
        case = WorkCase(
            document_id=document.id,
            status=CaseStatus.approved,
            supplier_cnpj=SUPPLIER,
        )
        session.add(case)
        session.flush()
        session.add(
            ContractTerm(
                case_id=case.id,
                supplier_cnpj=SUPPLIER,
                contract_number=NUMBER,
                amendment_number=0,
                item="P-204",
                max_price=Decimal("118.00"),
                valid_from=date(2026, 1, 1),
                valid_until=date(2026, 12, 31),
                payment_term_days=30,
                clause="4.1",
                page=2,
            )
        )
        session.commit()
