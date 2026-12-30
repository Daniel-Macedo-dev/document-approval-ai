"""Refuses a dangerous file before anything opens it fully.

The server makes the cheap checks, which unpack nothing. Then a child
process, with a limit of time and memory, opens the file as the reader will.
Run as a module, this is that child: it needs no settings and no database.
"""

import gc
import io
import json
import logging
import os
import posixpath
import re
import struct
import subprocess
import sys
import threading
import zipfile
import zlib
from pathlib import Path
from typing import IO, Any
from unittest.mock import patch
from xml.etree import ElementTree

from app.statuses import DocumentType

logger = logging.getLogger(__name__)
_BACKEND = Path(__file__).parents[2]
_ONE_AT_A_TIME = threading.Lock()  # so that the openings take bounded memory
_OLE = bytes.fromhex("d0cf11e0a1b11ae1")  # an Office file locked by a password
_UNSTORABLE = re.compile(r"[\x00\ud800-\udfff]")  # no database text holds these
_MACRO_PART = re.compile(r"(^|[/\\])vbaProject\.bin$|^xl/macrosheets/", re.IGNORECASE)
_MACRO_TYPES = ("macroenabled", "macrosheet", "vbaproject")  # in a content type
_SPREADSHEET = "application/vnd.openxmlformats-officedocument.spreadsheetml."
_WORKBOOK = _SPREADSHEET + "sheet.main+xml"  # the only main type that is taken
_TEMPLATE = _SPREADSHEET + "template.main+xml"
_TEXTS = _SPREADSHEET + "sharedStrings+xml"
_TABS = ("worksheet", "chartsheet", "dialogsheet")  # kinds of relation to a tab
_TAB_TYPES = tuple(f"{_SPREADSHEET}{kind}+xml" for kind in _TABS)
_MAIN = "{http://schemas.openxmlformats.org/spreadsheetml/2006/main}"
_SHEET_ROOTS = tuple(f"{_MAIN}{kind}" for kind in _TABS)  # the root of a tab
_ID = "{http://schemas.openxmlformats.org/officeDocument/2006/relationships}id"
_RELATION = "{http://schemas.openxmlformats.org/package/2006/relationships}Relationship"


class Unsafe(ValueError):
    """The file is refused. The message is the detail code of the refusal."""


def check(content: bytes, type: DocumentType, name: str) -> int:
    """The number of pages or tabs of a file that is safe to keep."""
    from app.core.config import settings  # the child runs without settings

    if len(content) > settings.UPLOAD_MAX_BYTES:
        raise Unsafe("too_large")
    if _UNSTORABLE.search(name):
        raise Unsafe("bad_name")
    if type == DocumentType.delivery_sheet:
        _check_package(
            content, settings.XLSX_MAX_PARTS, settings.XLSX_MAX_UNPACKED_BYTES
        )
    elif not content.startswith(b"%PDF-"):
        raise Unsafe("wrong_type")
    return _open_apart(
        content,
        type,
        settings.UPLOAD_MAX_PAGES,
        settings.OPENING_MEMORY_MB,
        settings.OPENING_SECONDS,
    )


def _check_package(content: bytes, max_parts: int, max_unpacked: int) -> None:
    """Checks an xlsx by its list of parts, and unpacks none of them."""
    if content.startswith(_OLE) and "EncryptedPackage".encode("utf-16-le") in content:
        raise Unsafe("password_protected")
    if not content.startswith(b"PK\x03\x04"):
        raise Unsafe("wrong_type")
    try:
        with zipfile.ZipFile(io.BytesIO(content)) as package:
            parts = package.infolist()
            unpacked = sum(part.file_size for part in parts)
            if len(parts) > max_parts or unpacked > max_unpacked:
                raise Unsafe("compressed_bomb")
            if any(part.flag_bits & 1 for part in parts):
                raise Unsafe("password_protected")
            methods = {zipfile.ZIP_STORED, zipfile.ZIP_DEFLATED}
            if any(part.compress_type not in methods for part in parts):
                raise Unsafe("damaged")
            names = {part.filename for part in parts}
            # Readers disagree on which of two parts of one name they read, and
            # only some take a name from the Unicode extra field
            renamed = any(part.filename != part.orig_filename for part in parts)
            if renamed or len({name.casefold() for name in names}) < len(parts):
                raise Unsafe("damaged")
            if "[Content_Types].xml" not in names:
                raise Unsafe("wrong_type")
            if any(map(_MACRO_PART.search, names)):
                raise Unsafe("macros")
    except Unsafe:
        raise
    except Exception:  # zipfile raises many kinds of error for a bad file
        raise Unsafe("damaged")


def _check_parts(content: bytes) -> int:
    """For the child, as this unpacks: each part is sound, and no type runs code.

    Gives the number of tabs that the workbook names.
    """
    with zipfile.ZipFile(io.BytesIO(content)) as package:
        _check_sizes(content, package)
        types = ElementTree.fromstring(package.read("[Content_Types].xml"))
        for element in types.iter():
            # The parsed value: in the bytes, a letter can be written in other ways
            kind = element.get("ContentType", "").lower()
            if any(word in kind for word in _MACRO_TYPES):
                raise Unsafe("macros")
        return _check_workbook(package, types)


def _check_sizes(content: bytes, package: zipfile.ZipFile) -> None:
    """The listed sizes and checksums are those of the bytes that the file holds."""
    parts = sorted(package.infolist(), key=lambda part: part.header_offset)
    places = [part.header_offset for part in parts] + [package.start_dir]
    if places[0]:  # bytes before the first part
        raise Unsafe("damaged")
    for part, after in zip(parts, places[1:], strict=True):
        package.open(part).close()  # the header at that place is of this part
        name, extra = struct.unpack_from("<2H", content, part.header_offset + 26)
        start = part.header_offset + 30 + name + extra
        end = start + part.compress_size
        data, whole = content[start:end], True
        if part.compress_type == zipfile.ZIP_DEFLATED and data:  # a folder has none
            stream = zlib.decompressobj(-zlib.MAX_WBITS)
            data = stream.decompress(data, part.file_size + 1)
            whole = stream.eof and not stream.unused_data
        if (
            end > after
            or content[end:after] not in _descriptors(part)  # up to the next part
            or not whole
            or (len(data), zlib.crc32(data)) != (part.file_size, part.CRC)
        ):
            raise Unsafe("damaged")


def _descriptors(part: zipfile.ZipInfo) -> list[bytes]:
    """What may stand between the bytes of a part and the next part."""
    if not part.flag_bits & 8:  # written to a stream: the sizes follow the bytes
        return [b""]
    values = (part.CRC, part.compress_size, part.file_size)
    bare = [struct.pack("<3L", *values), struct.pack("<L2Q", *values)]
    return bare + [b"PK\x07\x08" + each for each in bare]


def _relations(package: zipfile.ZipFile, name: str) -> dict[str, tuple[str, str]]:
    """By id, the kind of each relation of a list and the part that it names."""
    folder = posixpath.dirname(posixpath.dirname(name))
    found: dict[str, tuple[str, str]] = {}
    for element in ElementTree.fromstring(package.read(name)).iter(_RELATION):
        number, target = element.get("Id", ""), element.get("Target", "")
        if number in found:
            raise Unsafe("damaged")
        if element.get("TargetMode") != "External" and not target.startswith("#"):
            part = posixpath.normpath(posixpath.join("/", folder, target))[1:]
            found[number] = (element.get("Type", "").rpartition("/")[2], part)
    return found


def _check_workbook(package: zipfile.ZipFile, types: ElementTree.Element) -> int:
    """What the package says of itself is what it holds. Gives the tabs it names."""
    names = set(package.namelist())
    declared: dict[str, str] = {}  # the content type of each part named
    defaults: dict[str, str] = {}  # and of each extension
    for element in types:
        kind = element.get("ContentType", "")
        if (named_part := element.get("PartName")) is None:
            defaults[element.get("Extension", "").lower()] = kind
        elif (part := named_part.removeprefix("/")) in declared:
            raise Unsafe("damaged")
        else:
            declared[part] = kind
    relations = {
        name: _relations(package, name) for name in names if name.endswith(".rels")
    }

    # The workbook is found by its relation and its type, never by its name
    root = relations.get("_rels/.rels", {}).values()
    mains = [part for kind, part in root if kind == "officeDocument"]
    if len(mains) != 1:
        raise Unsafe("wrong_type")
    main = mains[0]
    if main not in names:
        raise Unsafe("damaged")
    extension = posixpath.splitext(main)[1][1:].lower()
    others = [kind for part, kind in declared.items() if part != main]
    # openpyxl takes a part by its type: no other may look like the workbook
    if (
        declared.get(main, defaults.get(extension)) != _WORKBOOK
        or _WORKBOOK in others
        or _TEMPLATE in others
    ):
        raise Unsafe("wrong_type")
    if main not in declared and main != "xl/workbook.xml":
        raise Unsafe("damaged")  # typed by default, openpyxl looks only there

    folder, base = posixpath.split(main)
    book = relations.get(posixpath.join(folder, "_rels", f"{base}.rels"), {})
    texts = [part for part, kind in declared.items() if kind == _TEXTS]
    used = {part for kind, part in book.values() if kind == "sharedStrings"}
    if len(texts) > 1 or not used <= set(texts) <= names:
        raise Unsafe("damaged")

    listed = ElementTree.fromstring(package.read(main))
    tabs = listed.findall(f"{_MAIN}sheets/{_MAIN}sheet")
    named = [book.get(tab.get(_ID, ""), ("", ""))[1] for tab in tabs]
    held = {part for kind, part in book.values() if kind in _TABS}
    held |= {part for part, kind in declared.items() if kind in _TAB_TYPES}
    held &= names  # a type or a relation with no part holds no tab
    # A tab without its part, two on one part, or a part that no tab names
    if len(set(named)) < len(named) or set(named) != held:
        raise Unsafe("damaged")
    for part in named:  # the reader takes another XML as a tab with no cells
        with package.open(part) as stream:
            _check_tab(stream)
    return len(named)


def _check_tab(stream: IO[bytes]) -> None:
    """The root is of a tab, and its rows, if any, are of the main namespace."""
    depth = 0
    for event, element in ElementTree.iterparse(stream, events=("start", "end")):
        if event == "end":
            depth -= 1
            element.clear()  # only the shape counts: memory is limited
            continue
        if depth == 0 and element.tag not in _SHEET_ROOTS:
            raise Unsafe("damaged")
        if depth == 1 and element.tag.rpartition("}")[2] == "sheetData":
            if element.tag != f"{_MAIN}sheetData":  # read as a tab with no cells
                raise Unsafe("damaged")
            return  # the reader reads the rows: no need to parse them here
        depth += 1


def _open_apart(
    content: bytes, type: DocumentType, max_pages: int, memory: int, seconds: float
) -> int:
    """Has the child open the file, and gives what it counted."""
    command = [sys.executable, "-m", "app.reading.safety", type.value]
    # Only these: the child reads a file nobody trusts, and gets no secret
    environment = {
        "PATH": os.environ.get("PATH", os.defpath),
        "OPENBLAS_NUM_THREADS": "1",  # numpy would take memory for every core
    }
    with _ONE_AT_A_TIME:
        try:
            child = subprocess.run(
                [*command, str(max_pages), str(memory)],
                input=content,
                capture_output=True,
                timeout=seconds,
                cwd=_BACKEND,
                env=environment,
            )
        except subprocess.TimeoutExpired:
            raise Unsafe("too_large")
    try:
        answer = json.loads(child.stdout) if child.returncode == 0 else None
    except ValueError:
        answer = None
    match answer:
        case {"pages": int(pages)}:
            return pages
        case {"refused": str(code)}:
            raise Unsafe(code)
    error = child.stderr[-2000:].decode(errors="replace")
    logger.error("The opening of a file ended with %s: %s", child.returncode, error)
    raise Unsafe("damaged")


def _read_sheet(content: bytes) -> int:
    """Runs all that the reader runs on a sheet. Gives the tabs that it read."""
    from app.reading import sheet

    real = sheet._tabs
    tabs: list[Any] = []

    def remembered(data: bytes) -> list[Any]:
        tabs.extend(real(data))
        return tabs

    with patch.object(sheet, "_tabs", remembered):  # so as not to load it again
        pages = sheet._read(content, None).pages_received
    if not pages:  # `_read` takes a MemoryError for a bad file too: meet it again
        gc.collect()  # the first try left its cells in reference cycles
        real(content)
    # With columns that a person confirms, the reader looks for quantities in the
    # tabs also when code proposed none: its cost is cells by titles
    for tab in tabs:
        sheet._has_quantities(tab, 0)
    return pages


def opened(content: bytes, type: DocumentType, max_pages: int) -> int:
    """Opens all of the file as the reader will, and counts its pages or tabs."""
    # Loaded here: the child limits its memory before the libraries come
    from app.reading import pdf

    try:
        if type == DocumentType.delivery_sheet:
            named = _check_parts(content)  # before openpyxl reads any of them
            if named > max_pages:  # before any tab is read
                raise Unsafe("too_many_pages")
            pages = _read_sheet(content)
            if pages != named:  # the reader left a tab out, or read another list
                raise Unsafe("damaged")
        else:
            try:
                document = pdf.pypdfium2.PdfDocument(content)
            except pdf.pypdfium2.PdfiumError:
                error = pdf.pdfium.FPDF_GetLastError()
                locked = error == pdf.pdfium.FPDF_ERR_PASSWORD
                raise Unsafe("password_protected" if locked else "damaged")
            pages = len(document)
            document.close()
            if pages > max_pages:  # before any page is walked
                raise Unsafe("too_many_pages")
            pdf.extract(content)
    except Unsafe, MemoryError:
        raise
    except Exception:  # the libraries raise many kinds of error for a bad file
        raise Unsafe("damaged")
    if not pages:
        raise Unsafe("damaged")
    return pages


def _child(kind: str, max_pages: str, memory: str) -> None:
    import resource  # not on Windows, where the module must still import

    limit = int(memory) * 1024 * 1024
    resource.setrlimit(resource.RLIMIT_AS, (limit, limit))
    answer = '{"refused": "too_large"}'  # made now: no memory may be left later
    try:
        pages = opened(sys.stdin.buffer.read(), DocumentType(kind), int(max_pages))
        answer = json.dumps({"pages": pages})
    except Unsafe as refusal:
        answer = json.dumps({"refused": str(refusal)})
    except MemoryError:
        pass
    sys.stdout.write(answer)


if __name__ == "__main__":
    _child(*sys.argv[1:])
