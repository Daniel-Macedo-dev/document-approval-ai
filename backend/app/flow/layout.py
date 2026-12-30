"""The confirmed columns of a delivery sheet, known by supplier and column titles."""

import functools
from collections.abc import Collection
from typing import Any

from sqlmodel import Session, col, select

from app.core.config import settings
from app.models import SheetLayout
from app.reading import Reading
from app.reading.sheet import ColumnNotFound, SheetHeader, read_header, read_sheet
from app.schemas.cases import CaseSheetColumns
from app.truth import SheetColumns

# By supplier CNPJ and header fingerprint: the stored columns
Layouts = dict[tuple[str, str], dict[str, Any]]


@functools.lru_cache(maxsize=1024)  # a stored file never changes under its name
def _header(fingerprint: str) -> SheetHeader:
    return read_header((settings.FILES_DIR / fingerprint).read_bytes())


def header_of(fingerprint: str) -> SheetHeader | None:
    """Of the stored file of a document. None: the file is not there."""
    try:
        return _header(fingerprint)
    except FileNotFoundError:  # not cached: the file is looked for again
        return None


def layouts(session: Session, suppliers: Collection[str]) -> Layouts:
    """Of all these suppliers, in one query."""
    query = select(SheetLayout).where(col(SheetLayout.supplier_cnpj).in_(suppliers))
    rows = session.exec(query)
    return {(r.supplier_cnpj, r.header_fingerprint): r.columns for r in rows}


def _confirmed(known: Layouts, fingerprint: str, supplier: str) -> SheetColumns | None:
    if all(cnpj != supplier for cnpj, _ in known):
        return None  # and the file is not read
    header = header_of(fingerprint)
    if header is None or not header.header_fingerprint:
        return None
    columns = known.get((supplier, header.header_fingerprint))
    if columns is None or header.columns is None:
        return None
    # The letters of the layout. The rows are of this file: its header may stand
    # elsewhere, and the stored rows would then drop its first lines
    rows = header.columns.header_rows
    return SheetColumns.model_validate(columns | {"header_rows": rows})


async def confirmed_reading(
    known: Layouts, fingerprint: str, supplier: str
) -> Reading | None:
    """The sheet read with its confirmed columns. None: they are not confirmed."""
    if (columns := _confirmed(known, fingerprint, supplier)) is None:
        return None
    try:
        content = (settings.FILES_DIR / fingerprint).read_bytes()
        return await read_sheet(content, columns)
    except FileNotFoundError, ColumnNotFound:
        return None


def shown_columns(
    session: Session, fingerprint: str, supplier: str
) -> CaseSheetColumns | None:
    """The confirmed columns, else those that code proposes. None: neither."""
    columns = _confirmed(layouts(session, [supplier]), fingerprint, supplier)
    confirmed = columns is not None
    if not confirmed and (header := header_of(fingerprint)):
        columns = header.columns
    if columns is None:
        return None
    return CaseSheetColumns(**columns.model_dump(), confirmed=confirmed)
