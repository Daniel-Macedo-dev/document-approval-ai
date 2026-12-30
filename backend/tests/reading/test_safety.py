"""Dangerous files, built here: each is refused with its own reason."""

import hashlib
import io
import re
import struct
import subprocess
import sys
import time
import warnings
import zipfile
import zlib
from collections.abc import Callable
from pathlib import Path
from typing import Any, NoReturn
from xml.etree import ElementTree

import openpyxl
import pypdfium2
import pytest
from openpyxl.chart import BarChart, Reference
from openpyxl.comments import Comment
from openpyxl.utils import get_column_letter
from openpyxl.workbook import Workbook

from app.core.config import settings
from app.reading import safety, sheet
from app.statuses import DocumentType

INVOICE = DocumentType.invoice
SHEET = DocumentType.delivery_sheet
DATA = Path(__file__).parents[3] / "data"
FILES = [
    *sorted(DATA.glob("invoices/pdf/*.pdf")),
    *sorted(DATA.glob("contracts/pdf/*.pdf")),
    *sorted(DATA.glob("delivery_sheets/xlsx/*.xlsx")),
]
TYPES = "[Content_Types].xml"
FIRST_TAB = "xl/worksheets/sheet1.xml"
# The 32 bytes that pad a password, from the PDF specification
PADDING = bytes.fromhex(
    "28bf4e5e4e758a4164004e56fffa01082e2e00b6d0683e802f0ca9fe6453697a"
)


def refusal(content: bytes, type: DocumentType = INVOICE, name: str = "a") -> str:
    """The detail code of a refusal, which takes under 5 seconds."""
    started = time.monotonic()
    with pytest.raises(safety.Unsafe) as refused:
        safety.check(content, type, name)
    assert time.monotonic() - started < 5
    return str(refused.value)


def pdf_of(pages: int) -> bytes:
    document = pypdfium2.PdfDocument.new()
    for _ in range(pages):
        document.new_page(595, 842)
    buffer = io.BytesIO()
    document.save(buffer)
    document.close()
    return buffer.getvalue()


def _rc4(key: bytes, data: bytes) -> bytes:
    state, j = list(range(256)), 0
    for i in range(256):
        j = (j + state[i] + key[i % len(key)]) % 256
        state[i], state[j] = state[j], state[i]
    i = j = 0
    mixed = bytearray()
    for byte in data:
        i = (i + 1) % 256
        j = (j + state[i]) % 256
        state[i], state[j] = state[j], state[i]
        mixed.append(byte ^ state[(state[i] + state[j]) % 256])
    return bytes(mixed)


def locked_pdf(password: bytes) -> bytes:
    """One page, under the standard security handler of revision 2."""

    def padded(word: bytes) -> bytes:
        return (word + PADDING)[:32]

    owner = _rc4(hashlib.md5(padded(b"owner")).digest()[:5], padded(password))
    permissions = (-4).to_bytes(4, "little", signed=True)
    identity = bytes(range(16))
    seed = padded(password) + owner + permissions + identity
    user = _rc4(hashlib.md5(seed).digest()[:5], PADDING)
    objects = [
        "<< /Type /Catalog /Pages 2 0 R >>",
        "<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
        "<< /Type /Page /Parent 2 0 R /MediaBox [0 0 595 842] >>",
        f"<< /Filter /Standard /V 1 /R 2 /P -4 /O <{owner.hex()}> /U <{user.hex()}> >>",
    ]
    content = b"%PDF-1.4\n"
    offsets = []
    for number, body in enumerate(objects, start=1):
        offsets.append(len(content))
        content += f"{number} 0 obj\n{body}\nendobj\n".encode()
    table = "".join(f"{offset:010} 00000 n \n" for offset in offsets)
    ids = f"[<{identity.hex()}> <{identity.hex()}>]"
    end = (
        f"xref\n0 5\n0000000000 65535 f \n{table}"
        f"trailer\n<< /Size 5 /Root 1 0 R /Encrypt 4 0 R /ID {ids} >>\n"
        f"startxref\n{len(content)}\n%%EOF\n"
    )
    return content + end.encode()


def saved(book: Workbook) -> bytes:
    buffer = io.BytesIO()
    book.save(buffer)
    return buffer.getvalue()


def workbook(tabs: int = 1) -> bytes:
    book = openpyxl.Workbook()
    book.worksheets[0]["A1"] = "Código"
    for _ in range(tabs - 1):
        book.create_sheet()
    return saved(book)


def parts_of(content: bytes) -> dict[str, bytes]:
    with zipfile.ZipFile(io.BytesIO(content)) as source:
        return {name: source.read(name) for name in source.namelist()}


def package(parts: dict[str, bytes], method: int = zipfile.ZIP_DEFLATED) -> bytes:
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", method) as made:
        for name, data in parts.items():
            made.writestr(name, data)
    return buffer.getvalue()


def with_parts(parts: dict[str, bytes]) -> bytes:
    """A workbook with these parts added or replaced."""
    return package(parts_of(workbook()) | parts)


def listed_wrong(flag_bits: int = 0, crc: int = 0) -> bytes:
    """A workbook whose list of parts is wrong about the part of the types."""
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as made:
        for name, data in parts_of(workbook()).items():
            made.writestr(name, data)
        info = made.getinfo(TYPES)  # the list is written as the file is closed
        info.flag_bits |= flag_bits
        info.CRC ^= crc
    return buffer.getvalue()


def macro_types(word: str = "macroEnabled") -> bytes:
    """The part of the types, said to be of a workbook with macros."""
    types = parts_of(workbook())[TYPES]
    changed = types.replace(b"sheet.main+xml", f"sheet.{word}.main+xml".encode())
    assert changed != types
    return changed


def macro_typed(encoding: str = "utf-8", word: str = "macroEnabled") -> bytes:
    return with_parts({TYPES: macro_types(word).decode().encode(encoding)})


def two_types(name: str) -> bytes:
    """The types twice: with macros under `name`, then plain under their own."""
    buffer = io.BytesIO()
    with warnings.catch_warnings():
        warnings.simplefilter("ignore", UserWarning)  # of a name used twice
        with zipfile.ZipFile(buffer, "w") as made:
            made.writestr(name, macro_types())
            for part, data in parts_of(workbook()).items():
                made.writestr(part, data)
    return buffer.getvalue()


def with_type(part: str, content_type: str) -> bytes:
    """A workbook with one more part, said to be of this content type."""
    override = f'<Override PartName="/{part}" ContentType="{content_type}"/></Types>'
    types = parts_of(workbook())[TYPES]
    changed = types.replace(b"</Types>", override.encode())
    assert changed != types
    return with_parts({TYPES: changed, part: b"<x/>"})


def false_size(data: bytes, size: int, crc: int | None = None) -> bytes:
    """A workbook with one more part, listed with a size that is not its own.

    With no `crc`, the list keeps the true one.
    """
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as made:
        for name, part in parts_of(workbook()).items():
            made.writestr(name, part)
        made.writestr("xl/extra.bin", data)
        info = made.getinfo("xl/extra.bin")  # the list is written as the file is closed
        info.file_size = size
        if crc is not None:
            info.CRC = crc
    return buffer.getvalue()


def declared_empty(crc: int | None = None) -> bytes:
    """A large part that the list of parts gives no bytes."""
    return false_size(bytes(2 * settings.XLSX_MAX_UNPACKED_BYTES), 0, crc)


def merged_everything() -> bytes:
    """A tiny file with one merged range over every cell that a tab can have."""
    tab = parts_of(workbook())[FIRST_TAB]
    merged = b'<mergeCells count="1"><mergeCell ref="A1:XFD1048576"/></mergeCells>'
    assert b"</sheetData>" in tab
    changed = tab.replace(b"</sheetData>", b"</sheetData>" + merged)
    return with_parts({FIRST_TAB: changed})


def declaring_texts(types: bytes) -> bytes:
    """The part of the types, which names the shared texts: openpyxl needs it."""
    if b"sharedStrings" in types:
        return types
    return typed(types, TEXTS, f"{SHEETML}sharedStrings+xml")


def hidden_text(tabs: int, cells: int, text: str) -> bytes:
    """Tabs of hidden cells that share one long text, which the reader joins."""
    space = 'xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main"'
    rows = "".join(
        f'<row r="{n}"><c r="A{n}" t="s"><v>0</v></c></row>'
        for n in range(1, cells + 1)
    )
    tab = (
        f'<worksheet {space}><cols><col min="1" max="1" hidden="1"/></cols>'
        f"<sheetData>{rows}</sheetData></worksheet>"
    )
    strings = f"<sst {space}><si><t>{text}</t></si></sst>"
    parts = parts_of(workbook(tabs))
    for n in range(1, tabs + 1):
        name = f"xl/worksheets/sheet{n}.xml"
        assert name in parts
        parts[name] = tab.encode()
    types = declaring_texts(parts[TYPES])
    return package(parts | {TYPES: types, TEXTS: strings.encode()})


def much_hidden_text() -> bytes:
    return hidden_text(1, 2000, "a " * 100_000 + "a")


def hidden_text_of_tabs(tabs: int) -> bytes:
    """Each tab holds 40 MB of hidden text, in long words to keep lists short."""
    return hidden_text(tabs, 400, "a" * 100_000)


@pytest.mark.parametrize(
    ("build", "type", "detail"),
    [
        pytest.param(
            lambda: b"%PDF-" + bytes(settings.UPLOAD_MAX_BYTES),
            INVOICE,
            "too_large",
            id="bytes",
        ),
        pytest.param(
            lambda: pdf_of(settings.UPLOAD_MAX_PAGES + 1),
            INVOICE,
            "too_many_pages",
            id="pages",
        ),
        pytest.param(
            lambda: workbook(settings.UPLOAD_MAX_PAGES + 1),
            SHEET,
            "too_many_pages",
            id="tabs",
        ),
        pytest.param(
            lambda: locked_pdf(b"secret"),
            INVOICE,
            "password_protected",
            id="pdf-password",
        ),
        pytest.param(
            lambda: safety._OLE + "EncryptedPackage".encode("utf-16-le"),
            SHEET,
            "password_protected",
            id="xlsx-password",
        ),
        pytest.param(
            lambda: listed_wrong(flag_bits=1),
            SHEET,
            "password_protected",
            id="zip-password",
        ),
        pytest.param(lambda: b"%PDF-1.7", INVOICE, "damaged", id="header-only"),
        pytest.param(lambda: pdf_of(0), INVOICE, "damaged", id="no-pages"),
        pytest.param(lambda: b"PK\x03\x04 cut", SHEET, "damaged", id="cut-zip"),
        pytest.param(
            lambda: package(parts_of(workbook()), zipfile.ZIP_BZIP2),
            SHEET,
            "damaged",
            id="zip-method",
        ),
        pytest.param(lambda: listed_wrong(crc=1), SHEET, "damaged", id="bad-part"),
        pytest.param(
            lambda: with_parts({"xl/workbook.xml": b"<not closed"}),
            SHEET,
            "damaged",
            id="bad-xml",
        ),
        pytest.param(lambda: b"\x89PNG\r\n\x1a\n", INVOICE, "wrong_type", id="png"),
        pytest.param(lambda: b"", INVOICE, "wrong_type", id="empty"),
        pytest.param(workbook, INVOICE, "wrong_type", id="xlsx-as-pdf"),
        pytest.param(lambda: pdf_of(1), SHEET, "wrong_type", id="pdf-as-xlsx"),
        pytest.param(lambda: safety._OLE, SHEET, "wrong_type", id="old-xls"),
        pytest.param(
            lambda: package({"a.txt": b"a"}), SHEET, "wrong_type", id="other-zip"
        ),
        pytest.param(
            lambda: with_parts(
                {f"xl/part{n}": b"" for n in range(settings.XLSX_MAX_PARTS)}
            ),
            SHEET,
            "compressed_bomb",
            id="many-parts",
        ),
        pytest.param(
            lambda: with_parts({"xl/big.bin": bytes(settings.XLSX_MAX_UNPACKED_BYTES)}),
            SHEET,
            "compressed_bomb",
            id="unpacks-large",
        ),
        pytest.param(
            lambda: with_parts({"xl/vbaProject.bin": b"x"}),
            SHEET,
            "macros",
            id="vba",
        ),
        pytest.param(
            lambda: with_parts({"other/VBAPROJECT.BIN": b"x"}),
            SHEET,
            "macros",
            id="vba-elsewhere",
        ),
        pytest.param(
            lambda: with_parts({"xl/macrosheets/sheet1.xml": b"<x/>"}),
            SHEET,
            "macros",
            id="macro-sheet",
        ),
        pytest.param(macro_typed, SHEET, "macros", id="macro-type"),
        pytest.param(
            lambda: macro_typed("utf-16"), SHEET, "macros", id="macro-type-utf-16"
        ),
        pytest.param(
            lambda: macro_typed(word="macro&#69;nabled"),
            SHEET,
            "macros",
            id="macro-type-by-reference",
        ),
        pytest.param(
            lambda: with_type("xl/code.bin", "application/vnd.ms-office.vbaProject"),
            SHEET,
            "macros",
            id="vba-under-another-name",
        ),
        pytest.param(
            lambda: with_type(
                "xl/other/sheet9.xml", "application/vnd.ms-excel.macrosheet+xml"
            ),
            SHEET,
            "macros",
            id="macro-sheet-elsewhere",
        ),
        pytest.param(declared_empty, SHEET, "damaged", id="false-size"),
        pytest.param(
            lambda: declared_empty(crc=0), SHEET, "damaged", id="false-size-empty-crc"
        ),
        pytest.param(
            lambda: false_size(b"declared, and more", 8, zlib.crc32(b"declared")),
            SHEET,
            "damaged",
            id="false-size-short",
        ),
        pytest.param(
            lambda: false_size(b"true", 5), SHEET, "damaged", id="false-size-long"
        ),
        pytest.param(lambda: two_types(TYPES), SHEET, "damaged", id="name-twice"),
        pytest.param(
            lambda: two_types(TYPES.lower()), SHEET, "damaged", id="name-in-other-case"
        ),
    ],
)
def test_a_dangerous_file_is_refused_with_its_reason(
    build: Callable[[], bytes], type: DocumentType, detail: str
) -> None:
    assert refusal(build(), type) == detail


@pytest.mark.parametrize("name", ["a\0.pdf", "a\ud800.pdf"], ids=["nul", "surrogate"])
def test_a_name_that_the_database_cannot_hold_is_refused(name: str) -> None:
    assert refusal(pdf_of(1), name=name) == "bad_name"


def test_the_locked_pdf_of_these_tests_is_a_sound_one() -> None:
    """With an empty password it opens: only the password is what refuses it."""
    assert safety.opened(locked_pdf(b""), INVOICE, 50) == 1


def test_as_many_pages_or_tabs_as_the_limit_are_accepted() -> None:
    limit = settings.UPLOAD_MAX_PAGES
    assert safety.check(pdf_of(limit), INVOICE, "a.pdf") == limit
    assert safety.check(workbook(limit), SHEET, "a.xlsx") == limit


def test_the_child_needs_no_settings(monkeypatch: pytest.MonkeyPatch) -> None:
    for name in ("PROJECT_NAME", "SECRET_KEY", "DATABASE_URL"):
        monkeypatch.delenv(name, raising=False)

    assert safety.check(pdf_of(1), INVOICE, "a.pdf") == 1


def test_the_child_receives_only_the_named_variables(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    for name in ("SECRET_KEY", "DATABASE_URL", "ERP_WRITE_KEY"):
        monkeypatch.setenv(name, "not for the child")
    given: list[list[str]] = []
    real = subprocess.run

    def run(command: list[str], **options: Any) -> Any:
        given.append(sorted(options["env"]))
        return real(command, **options)

    monkeypatch.setattr(subprocess, "run", run)

    assert safety.check(pdf_of(1), INVOICE, "a.pdf") == 1
    assert given == [["OPENBLAS_NUM_THREADS", "PATH"]]


def test_an_opening_that_takes_too_long_is_ended(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(settings, "OPENING_SECONDS", 0.01)

    assert refusal(pdf_of(1)) == "too_large"


@pytest.mark.parametrize(
    "build",
    [
        merged_everything,
        much_hidden_text,
        pytest.param(lambda: hidden_text_of_tabs(16), id="hidden-text-of-all-tabs"),
    ],
)
def test_a_file_that_passes_the_memory_limit_is_refused(
    build: Callable[[], bytes], monkeypatch: pytest.MonkeyPatch
) -> None:
    # With so much time, only the limit of memory can end it under 5 seconds
    monkeypatch.setattr(settings, "OPENING_SECONDS", 60)
    monkeypatch.setattr(settings, "OPENING_MEMORY_MB", 256)
    assert safety.check(workbook(), SHEET, "a.xlsx") == 1  # enough for a good one

    assert refusal(build(), SHEET) == "too_large"


def test_the_hidden_text_of_one_such_tab_fits_the_memory_limit(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(settings, "OPENING_SECONDS", 60)
    monkeypatch.setattr(settings, "OPENING_MEMORY_MB", 256)

    assert safety.check(hidden_text_of_tabs(1), SHEET, "a.xlsx") == 1


def test_a_child_that_dies_refuses_the_file_and_is_logged(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    caplog: pytest.LogCaptureFixture,
) -> None:
    dying = tmp_path / "python"
    dying.write_text("#!/bin/sh\necho boom >&2\nkill -9 $$\n")
    dying.chmod(0o755)
    monkeypatch.setattr(sys, "executable", str(dying))

    assert refusal(pdf_of(1)) == "damaged"
    assert "ended with -9: boom" in caplog.text


def in_process(content: bytes, type: DocumentType, max_pages: int, *_: object) -> int:
    return safety.opened(content, type, max_pages)


@pytest.mark.parametrize("path", FILES, ids=lambda path: path.stem)
def test_every_document_of_the_data_is_accepted(
    path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(safety, "_open_apart", in_process)  # for speed
    type = SHEET if path.suffix == ".xlsx" else INVOICE

    assert safety.check(path.read_bytes(), type, path.name) >= 1


def test_the_data_has_its_63_files() -> None:
    assert len(FILES) == 30 + 18 + 15


BOOK = "xl/workbook.xml"
BOOK_RELS = "xl/_rels/workbook.xml.rels"
ROOT_RELS = "_rels/.rels"
TEXTS = "xl/sharedStrings.xml"
EXTRA = "xl/extra.bin"
SHEETML = "application/vnd.openxmlformats-officedocument.spreadsheetml."
MAIN = "http://schemas.openxmlformats.org/spreadsheetml/2006/main"
OFFICE = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
ID = f"{{{OFFICE}}}id"


def changed(data: bytes, old: str, new: str) -> bytes:
    assert old.encode() in data
    return data.replace(old.encode(), new.encode())


def removed(data: bytes, pattern: str) -> bytes:
    """The XML without the one element that fits the pattern."""
    left, count = re.subn(pattern.encode(), b"", data)
    assert count == 1
    return left


def moved(name: str) -> bytes:
    """A workbook whose main part has this name, with relations and types in step."""
    parts = parts_of(workbook(2))
    folder, _, base = name.rpartition("/")
    relations = re.sub(rb'Target="(?!/)', b'Target="/xl/', parts.pop(BOOK_RELS))
    parts[f"{folder}/_rels/{base}.rels"] = relations
    parts[name] = parts.pop(BOOK)
    parts[ROOT_RELS] = changed(parts[ROOT_RELS], BOOK, name)
    parts[TYPES] = changed(parts[TYPES], f'"/{BOOK}"', f'"/{name}"')
    return package(parts)


def typed_by_default() -> bytes:
    """A workbook whose main type comes from `Default`, not from `Override`."""
    types = parts_of(workbook())[TYPES]
    types = removed(types, r'<Override[^>]*"/xl/workbook\.xml"[^>]*/>')
    types = changed(types, '"application/xml"', f'"{SHEETML}sheet.main+xml"')
    return with_parts({TYPES: types})


def with_tabs(change: Callable[[ElementTree.Element], object]) -> bytes:
    """A workbook of two tabs, with its list of tabs changed."""
    parts = parts_of(workbook(2))
    root = ElementTree.fromstring(parts[BOOK])
    listed = root.find(f"{{{MAIN}}}sheets")
    assert listed is not None
    change(listed)
    return package(parts | {BOOK: ElementTree.tostring(root)})


def without_tab(*, override: bool) -> bytes:
    """A workbook of two tabs that lacks the part of the first one it names."""
    parts = parts_of(workbook(2))
    del parts[FIRST_TAB]
    if not override:
        parts[TYPES] = removed(parts[TYPES], r'<Override[^>]*sheet1\.xml"[^>]*/>')
    return package(parts)


def with_texts(
    *, relation: bool = False, override: bool = False, part: bool = False
) -> bytes:
    """A workbook of one number that says it has shared texts, or holds them."""
    book = openpyxl.Workbook()
    book.worksheets[0]["A1"] = 1  # no cell needs a shared text
    parts = parts_of(saved(book))
    parts.pop(TEXTS, None)
    types = re.sub(rb'<Override[^>]*sharedStrings\.xml"[^>]*/>', b"", parts[TYPES])
    rels = re.sub(rb"<Relationship [^>]*sharedStrings[^>]*/>", b"", parts[BOOK_RELS])
    if override:
        kind = f'ContentType="{SHEETML}sharedStrings+xml"'
        added = f'<Override PartName="/{TEXTS}" {kind}/></Types>'
        types = changed(types, "</Types>", added)
    if relation:
        kind = f'Type="{OFFICE}/sharedStrings"'
        added = f'<Relationship Id="rId99" {kind} Target="/{TEXTS}"/></Relationships>'
        rels = changed(rels, "</Relationships>", added)
    if part:
        parts[TEXTS] = f'<sst xmlns="{MAIN}"/>'.encode()
    return package(parts | {TYPES: types, BOOK_RELS: rels})


class OneWay(io.BytesIO):
    """A target that cannot go back, as a network stream."""

    def tell(self) -> int:
        raise OSError("no way back")


def rewritten(method: int, *, streamed: bool = False, zip64: bool = False) -> bytes:
    """A workbook written by Python, with a folder entry and an empty part."""
    buffer = OneWay() if streamed else io.BytesIO()
    with zipfile.ZipFile(buffer, "w", method) as made:
        made.writestr("xl/media/", b"")
        made.writestr("xl/media/empty.bin", b"")
        for name, data in parts_of(workbook()).items():
            info = zipfile.ZipInfo(name)
            info.compress_type = method
            with made.open(info, "w", force_zip64=zip64) as target:
                target.write(data)
    return buffer.getvalue()


def listed_as(
    method: int, data: bytes, listed: dict[str, int], *, streamed: bool = False
) -> bytes:
    """A workbook with one more part, listed with these values in place of its own."""
    buffer = OneWay() if streamed else io.BytesIO()
    with zipfile.ZipFile(buffer, "w", method) as made:
        for name, part in parts_of(workbook()).items():
            made.writestr(name, part)
        made.writestr(EXTRA, data)
        info = made.getinfo(EXTRA)  # the list is written as the file is closed
        for field, value in listed.items():
            setattr(info, field, value)
    return buffer.getvalue()


ZEROS = {"compress_size": 0, "file_size": 0, "CRC": 0}


def packed_true(flush: int = zlib.Z_FINISH, after: bytes = b"") -> bytes:
    """A workbook with one more part, listed as the packed form of `true`.

    Its size and checksum are true: only the packed stream can be wrong.
    """
    squeeze = zlib.compressobj(wbits=-zlib.MAX_WBITS)
    data = squeeze.compress(b"true") + squeeze.flush(flush) + after
    listed = {
        "compress_type": zipfile.ZIP_DEFLATED,
        "file_size": 4,
        "CRC": zlib.crc32(b"true"),
    }
    return listed_as(zipfile.ZIP_STORED, data, listed)


def extra_named(header: str, other: str, data: bytes) -> bytes:
    """A workbook with one more part, which its Unicode extra field names too."""
    field = struct.pack("<BL", 1, zlib.crc32(header.encode())) + other.encode()
    info = zipfile.ZipInfo(header)
    info.extra = struct.pack("<2H", 0x7075, len(field)) + field
    buffer = io.BytesIO()
    with warnings.catch_warnings():
        warnings.simplefilter("ignore", UserWarning)  # of a name used twice
        with zipfile.ZipFile(buffer, "w") as made:
            for name, part in parts_of(workbook()).items():
                made.writestr(name, part)
            made.writestr(info, data)
    return buffer.getvalue()


def main_type(value: str) -> bytes:
    """A workbook whose main part is said to be of this content type."""
    types = parts_of(workbook())[TYPES]
    return with_parts({TYPES: changed(types, f"{SHEETML}sheet.main+xml", value)})


def without(content: bytes, part: str) -> bytes:
    parts = parts_of(content)
    del parts[part]
    return package(parts)


def replaced(content: bytes, part: str, data: bytes) -> bytes:
    parts = parts_of(content)
    assert part in parts
    return package(parts | {part: data})


def typed(types: bytes, part: str, content_type: str) -> bytes:
    """The part of the types, with one more `Override`."""
    added = f'<Override PartName="/{part}" ContentType="{content_type}"/></Types>'
    return changed(types, "</Types>", added)


def related(relations: bytes, kind: str, part: str) -> bytes:
    """A list of relations, with one more to this part."""
    added = f'<Relationship Id="rId99" Type="{OFFICE}/{kind}" Target="/{part}"/>'
    return changed(relations, "</Relationships>", f"{added}</Relationships>")


def missing_drawing() -> bytes:
    kind = "application/vnd.openxmlformats-officedocument.drawing+xml"
    types = parts_of(workbook())[TYPES]
    return with_parts({TYPES: typed(types, "xl/drawings/drawing2.xml", kind)})


def missing_printer_settings() -> bytes:
    """The first tab has printer settings that the file lacks."""
    part = "xl/printerSettings/printerSettings1.bin"
    types = typed(parts_of(workbook())[TYPES], part, f"{SHEETML}printerSettings")
    space = "http://schemas.openxmlformats.org/package/2006/relationships"
    empty = f'<Relationships xmlns="{space}"></Relationships>'.encode()
    relations = related(empty, "printerSettings", part)
    return with_parts({TYPES: types, "xl/worksheets/_rels/sheet1.xml.rels": relations})


def stale_tab() -> bytes:
    """A type and a relation of a tab that is not there, and that no tab names."""
    parts, part = parts_of(workbook()), "xl/worksheets/sheet9.xml"
    types = typed(parts[TYPES], part, f"{SHEETML}worksheet+xml")
    relations = related(parts[BOOK_RELS], "worksheet", part)
    return with_parts({TYPES: types, BOOK_RELS: relations})


def without_book() -> bytes:
    """Neither the workbook that the root names nor its type."""
    parts = parts_of(workbook())
    del parts[BOOK]
    parts[TYPES] = removed(parts[TYPES], r'<Override[^>]*"/xl/workbook\.xml"[^>]*/>')
    return package(parts)


def one_part_for_two_tabs() -> bytes:
    """Two tabs on one part, and nothing left of the part of the second one."""
    parts = parts_of(with_tabs(lambda tabs: tabs[1].set(ID, tabs[0].get(ID, ""))))
    del parts["xl/worksheets/sheet2.xml"]
    parts[TYPES] = removed(parts[TYPES], r'<Override[^>]*sheet2\.xml"[^>]*/>')
    parts[BOOK_RELS] = removed(
        parts[BOOK_RELS], r'<Relationship [^>]*sheet2\.xml"[^>]*/>'
    )
    return package(parts)


def default_typed_beside_a_decoy() -> bytes:
    """A main part typed by `Default`, with another where openpyxl would look."""
    parts = parts_of(workbook(2))
    types = removed(parts[TYPES], r'<Override[^>]*"/xl/workbook\.xml"[^>]*/>')
    parts[TYPES] = changed(types, '"application/xml"', f'"{SHEETML}sheet.main+xml"')
    parts["xl/book.xml"] = parts[BOOK]
    parts["xl/_rels/book.xml.rels"] = parts[BOOK_RELS]
    parts[ROOT_RELS] = changed(parts[ROOT_RELS], BOOK, "xl/book.xml")
    return package(parts)


def twice(part: str, pattern: str) -> bytes:
    """A workbook whose part holds two times the element that fits the pattern."""
    data = parts_of(workbook())[part]
    again, count = re.subn(pattern.encode(), rb"\g<0>\g<0>", data)
    assert count == 1
    return with_parts({part: again})


def after_junk() -> bytes:
    """A workbook with bytes before its first part, and places that count them."""
    buffer = io.BytesIO()
    buffer.write(b"PK\x03\x04junk")
    with zipfile.ZipFile(buffer, "w") as made:
        for name, data in parts_of(workbook()).items():
            made.writestr(name, data)
    return buffer.getvalue()


def rich_workbook() -> bytes:
    """Thirteen tabs: a chart, a comment, a link out, a hidden and a chart tab."""
    book = openpyxl.Workbook()
    first = book.worksheets[0]
    first.append(["Código", 1])
    first["A1"].comment = Comment("Conferido", "Recebimento")
    first["B1"].hyperlink = "https://example.com/"
    for target in (first, book.create_chartsheet()):
        chart = BarChart()
        chart.add_data(Reference(first, min_col=2, min_row=1, max_row=1))
        target.add_chart(chart)
    book.create_sheet().sheet_state = "hidden"
    for _ in range(10):
        book.create_sheet()
    return saved(book)


@pytest.mark.parametrize(
    ("build", "tabs"),
    [
        pytest.param(lambda: moved("xl/workbook2.xml"), 2, id="main-other-name"),
        pytest.param(lambda: moved("xl/Workbook.xml"), 2, id="main-other-case"),
        pytest.param(lambda: moved("book/main.xml"), 2, id="main-other-folder"),
        pytest.param(typed_by_default, 1, id="main-type-by-default"),
        pytest.param(lambda: with_tabs(lambda listed: None), 2, id="every-tab"),
        pytest.param(rich_workbook, 13, id="rich"),
        pytest.param(
            lambda: with_texts(relation=True, override=True, part=True),
            1,
            id="shared-texts",
        ),
        pytest.param(lambda: rewritten(zipfile.ZIP_STORED), 1, id="stored"),
        pytest.param(lambda: rewritten(zipfile.ZIP_DEFLATED), 1, id="deflated"),
        pytest.param(
            lambda: rewritten(zipfile.ZIP_STORED, streamed=True),
            1,
            id="stored-to-a-stream",
        ),
        pytest.param(
            lambda: rewritten(zipfile.ZIP_DEFLATED, streamed=True),
            1,
            id="deflated-to-a-stream",
        ),
        pytest.param(
            lambda: rewritten(zipfile.ZIP_DEFLATED, zip64=True), 1, id="zip64"
        ),
        pytest.param(
            lambda: rewritten(zipfile.ZIP_DEFLATED, streamed=True, zip64=True),
            1,
            id="zip64-to-a-stream",
        ),
        pytest.param(
            lambda: extra_named(EXTRA, EXTRA, b"x"), 1, id="same-name-in-extra"
        ),
        pytest.param(
            lambda: without(workbook(2), "xl/theme/theme1.xml"), 2, id="no-theme"
        ),
        pytest.param(missing_drawing, 1, id="no-drawing"),
        pytest.param(missing_printer_settings, 1, id="no-printer-settings"),
        pytest.param(stale_tab, 1, id="stale-tab"),
        pytest.param(
            lambda: replaced(
                workbook(),
                FIRST_TAB,
                f'<x:worksheet xmlns:x="{MAIN}"><x:sheetData><x:row r="1">'
                '<x:c r="A1"><x:v>1</x:v></x:c></x:row></x:sheetData>'
                "</x:worksheet>".encode(),
            ),
            1,
            id="prefixed-namespace",
        ),
    ],
)
def test_an_ordinary_workbook_is_accepted(
    build: Callable[[], bytes], tabs: int
) -> None:
    assert safety.check(build(), SHEET, "a.xlsx") == tabs


@pytest.mark.parametrize(
    "build",
    [
        pytest.param(lambda: without_tab(override=True), id="tab-missing"),
        pytest.param(lambda: without_tab(override=False), id="tab-missing-by-relation"),
        pytest.param(
            lambda: with_tabs(lambda tabs: tabs[0].attrib.pop(ID)), id="tab-with-no-id"
        ),
        pytest.param(
            lambda: with_tabs(lambda tabs: tabs[0].set(ID, "rId99")),
            id="tab-with-unknown-id",
        ),
        pytest.param(
            lambda: with_tabs(lambda tabs: tabs[1].set(ID, tabs[0].get(ID, ""))),
            id="two-tabs-on-one-part",
        ),
        pytest.param(
            lambda: with_tabs(lambda tabs: tabs.remove(tabs[1])), id="tab-not-named"
        ),
        pytest.param(
            lambda: with_texts(relation=True), id="shared-texts-missing-by-relation"
        ),
        pytest.param(
            lambda: with_texts(override=True), id="shared-texts-missing-by-type"
        ),
        pytest.param(
            lambda: with_texts(relation=True, part=True), id="shared-texts-not-typed"
        ),
        pytest.param(
            lambda: listed_as(zipfile.ZIP_STORED, b"held", ZEROS), id="zeros-stored"
        ),
        pytest.param(
            lambda: listed_as(zipfile.ZIP_DEFLATED, b"held", ZEROS), id="zeros-deflated"
        ),
        pytest.param(
            lambda: listed_as(zipfile.ZIP_DEFLATED, b"held", ZEROS, streamed=True),
            id="zeros-to-a-stream",
        ),
        pytest.param(
            lambda: listed_as(
                zipfile.ZIP_STORED,
                b"held",
                {"compress_size": 3, "file_size": 3, "CRC": zlib.crc32(b"hel")},
            ),
            id="packed-size-short",
        ),
        pytest.param(lambda: packed_true(after=b"junk"), id="packed-size-long"),
        # No final block, yet the right length and checksum: only `stream.eof` tells
        pytest.param(lambda: packed_true(zlib.Z_SYNC_FLUSH), id="stream-never-ends"),
        pytest.param(
            lambda: listed_as(zipfile.ZIP_DEFLATED, b"held", {"CRC": 0}),
            id="false-checksum-of-a-part-nobody-reads",
        ),
        pytest.param(after_junk, id="bytes-before-the-first-part"),
        pytest.param(
            lambda: replaced(workbook(), FIRST_TAB, b"<nothing/>"), id="tab-no-sheet"
        ),
        pytest.param(
            lambda: replaced(
                workbook(),
                FIRST_TAB,
                b'<worksheet xmlns="urn:other"><sheetData><row r="1">'
                b'<c r="A1"><v>1</v></c></row></sheetData></worksheet>',
            ),
            id="tab-of-another-namespace",
        ),
        pytest.param(
            lambda: replaced(
                workbook(),
                FIRST_TAB,
                f'<worksheet xmlns="{MAIN}"><sheetData xmlns="urn:other"><row r="1">'
                '<c r="A1"><v>1</v></c></row></sheetData></worksheet>'.encode(),
            ),
            id="rows-of-another-namespace",
        ),
        pytest.param(
            lambda: replaced(
                workbook(),
                FIRST_TAB,
                f'<x:worksheet xmlns:x="{MAIN}"><sheetPr/><sheetData/>'
                "</x:worksheet>".encode(),
            ),
            id="rows-of-no-namespace",
        ),
        pytest.param(
            lambda: replaced(
                rich_workbook(), "xl/chartsheets/sheet1.xml", b"<nothing/>"
            ),
            id="chart-tab-no-sheet",
        ),
        pytest.param(without_book, id="workbook-missing"),
        pytest.param(one_part_for_two_tabs, id="one-part-and-no-other"),
        pytest.param(default_typed_beside_a_decoy, id="default-type-beside-a-decoy"),
        pytest.param(
            lambda: twice(BOOK_RELS, r'<Relationship [^>]*theme1\.xml"[^>]*/>'),
            id="relation-id-twice",
        ),
        pytest.param(
            lambda: twice(TYPES, r'<Override[^>]*theme1\.xml"[^>]*/>'),
            id="override-twice",
        ),
        pytest.param(
            lambda: extra_named(TYPES, "xl/other.xml", macro_types()),
            id="one-name-hidden-by-extra",
        ),
        pytest.param(
            lambda: extra_named("xl/other.xml", TYPES, macro_types()),
            id="one-name-made-by-extra",
        ),
    ],
)
def test_a_workbook_that_lies_about_its_parts_is_damaged(
    build: Callable[[], bytes],
) -> None:
    assert refusal(build(), SHEET) == "damaged"


def test_a_reader_that_leaves_a_tab_out_refuses_the_file(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    real = sheet._tabs
    monkeypatch.setattr(sheet, "_tabs", lambda content: real(content)[:-1])

    with pytest.raises(safety.Unsafe, match="damaged"):
        safety.opened(workbook(2), SHEET, settings.UPLOAD_MAX_PAGES)


@pytest.mark.parametrize(
    ("build", "detail"),
    [
        pytest.param(
            lambda: main_type(f"{SHEETML}template.main+xml"),
            "wrong_type",
            id="template",
        ),
        pytest.param(
            lambda: main_type("application/vnd.ms-excel.sheet.macroEnabled.main+xml"),
            "macros",
            id="with-macros",
        ),
        pytest.param(
            lambda: main_type(
                "application/vnd.ms-excel.template.macroEnabled.main+xml"
            ),
            "macros",
            id="template-with-macros",
        ),
        pytest.param(
            lambda: main_type("application/vnd.ms-excel.addin.macroEnabled.main+xml"),
            "macros",
            id="add-in",
        ),
        pytest.param(
            lambda: main_type(
                "application/vnd.ms-excel.sheet.binary.macroEnabled.main"
            ),
            "macros",
            id="binary",
        ),
        pytest.param(
            lambda: main_type("application/xml"), "wrong_type", id="other-type"
        ),
        pytest.param(
            lambda: with_type("xl/other/book.xml", f"{SHEETML}template.main+xml"),
            "wrong_type",
            id="template-beside-the-workbook",
        ),
        pytest.param(
            lambda: with_type("xl/other/book.xml", f"{SHEETML}sheet.main+xml"),
            "wrong_type",
            id="two-workbooks",
        ),
    ],
)
def test_only_the_ordinary_workbook_type_is_taken(
    build: Callable[[], bytes], detail: str
) -> None:
    assert refusal(build(), SHEET) == detail


@pytest.mark.parametrize(
    ("name", "type"),
    [
        ("invoices/pdf/inv-01.pdf", INVOICE),
        ("contracts/pdf/ct-01.pdf", DocumentType.contract),
        ("contracts/pdf/ct-02.pdf", DocumentType.amendment),
        ("delivery_sheets/xlsx/ent-01.xlsx", SHEET),
    ],
)
def test_the_child_accepts_a_document_of_each_type(
    name: str, type: DocumentType
) -> None:
    assert safety.check((DATA / name).read_bytes(), type, "a") >= 1


def of_rows(rows: str, after: str = "", text: str = "") -> bytes:
    """A workbook whose tab is these rows, with one shared text."""
    space = f'xmlns="{MAIN}"'
    tab = f"<worksheet {space}><sheetData>{rows}</sheetData>{after}</worksheet>"
    strings = f"<sst {space}><si><t>{text}</t></si></sst>"
    types = declaring_texts(parts_of(workbook())[TYPES])
    return with_parts({TYPES: types, FIRST_TAB: tab.encode(), TEXTS: strings.encode()})


def titles_of_one_text(columns: int) -> bytes:
    """Holds the search for the header: one row of titles of 30,000 letters each.

    Code reads the words of every title of that row again and again. The file
    stays small, and opens fast, as the titles share one text.
    """
    cells = "".join(
        f'<c r="{get_column_letter(n)}1" t="s"><v>0</v></c>'
        for n in range(1, columns + 1)
    )
    return of_rows(f'<row r="1">{cells}</row>', text=("cod " * 7500).strip())


def numbers_under_no_title() -> bytes:
    """Holds `_has_quantities`: 25,000 numbers and 32,768 titles of a quantity.

    Each of two ranges merged over every column gives a title in each column, and
    each number is compared with all of them. Code proposes no column here, so
    only the look for quantities in every tab pays this.
    """
    numbers = "".join(
        f'<row r="{n}"><c r="A{n}"><v>1</v></c></row>' for n in range(1, 25_001)
    )
    titles, merged = "", ""
    for n in (25_001, 25_002):
        titles += f'<row r="{n}"><c r="A{n}" t="s"><v>0</v></c></row>'
        merged += f'<mergeCell ref="A{n}:XFD{n}"/>'
    merged = f'<mergeCells count="2">{merged}</mergeCells>'
    return of_rows(numbers + titles, merged, "qtd")


def quantities_with_no_name() -> bytes:
    """Many rows for the look for totals (`_is_total`) to go through.

    Under a header that code proposes, 16,000 rows have a quantity and no code
    or description. None is a total, and each is compared with the sum of all
    the lines before it.
    """
    header = "".join(
        f'<c r="{letter}1" t="inlineStr"><is><t>{title}</t></is></c>'
        for letter, title in zip("ABC", ("Codigo", "Descricao", "Qtd"), strict=True)
    )
    lines = "".join(
        f'<row r="{n}"><c r="C{n}"><v>1</v></c></row>' for n in range(2, 16_002)
    )
    return of_rows(f'<row r="1">{header}</row>{lines}')


@pytest.mark.parametrize(
    "build",
    [
        pytest.param(lambda: titles_of_one_text(2_000), id="2000-long-titles"),
        pytest.param(lambda: titles_of_one_text(5_000), id="5000-long-titles"),
        numbers_under_no_title,
    ],
)
def test_a_small_sheet_that_would_hold_the_worker_is_refused(
    build: Callable[[], bytes],
) -> None:
    content = build()
    # Not refused for its size: only the time of what the reader does can do it
    assert len(content) < settings.UPLOAD_MAX_BYTES

    assert refusal(content, SHEET) == "too_large"


def test_many_rows_with_only_a_quantity_no_longer_hold_the_worker(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # Room for a slow machine, and still far less than adding up again took
    monkeypatch.setattr(settings, "OPENING_SECONDS", 20)

    assert safety.check(quantities_with_no_name(), SHEET, "a.xlsx") == 1


def test_the_workbook_is_loaded_no_more_often_than_the_reader_does(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    content = workbook(2)
    real = sheet.openpyxl.load_workbook
    loads: list[object] = []

    def load(*args: Any, **options: Any) -> Any:
        loads.append(args)
        return real(*args, **options)

    monkeypatch.setattr(sheet.openpyxl, "load_workbook", load)

    assert safety.opened(content, SHEET, settings.UPLOAD_MAX_PAGES) == 2
    assert len(loads) == 2  # one for the formulas, one for their results


def test_too_many_tabs_are_refused_before_any_is_read(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(sheet, "_read", lambda *_: pytest.fail("the tabs were read"))

    with pytest.raises(safety.Unsafe, match="too_many_pages"):
        safety.opened(workbook(3), SHEET, 2)


@pytest.mark.parametrize(
    ("error", "raised"),
    [(MemoryError, MemoryError), (ValueError, safety.Unsafe)],
    ids=["memory", "other"],
)
def test_an_error_that_the_reader_keeps_to_itself_is_met_again(
    error: type[Exception],
    raised: type[BaseException],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def fails(content: bytes) -> NoReturn:  # noqa: ARG001
        raise error

    monkeypatch.setattr(sheet, "_tabs", fails)

    with pytest.raises(raised):
        safety.opened(workbook(), SHEET, settings.UPLOAD_MAX_PAGES)
