"""Refuses a dangerous file before anything opens it fully.

The server makes the cheap checks, which unpack nothing. Then a child
process, with a limit of time and memory, opens the file as the reader will.
Run as a module, this is that child: it needs no settings and no database.
"""

import io
import json
import logging
import os
import re
import subprocess
import sys
import threading
import zipfile
from pathlib import Path
from xml.etree import ElementTree

from app.statuses import DocumentType

logger = logging.getLogger(__name__)
_BACKEND = Path(__file__).parents[2]
_ONE_AT_A_TIME = threading.Lock()  # so that the openings take bounded memory
_OLE = bytes.fromhex("d0cf11e0a1b11ae1")  # an Office file locked by a password
_UNSTORABLE = re.compile(r"[\x00\ud800-\udfff]")  # no database text holds these
_MACRO_PART = re.compile(r"(^|[/\\])vbaProject\.bin$|^xl/macrosheets/", re.IGNORECASE)
_MACRO_TYPES = ("macroenabled", "macrosheet", "vbaproject")  # in a content type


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
            # Readers disagree on which of two parts of one name they read
            if len({name.casefold() for name in names}) < len(parts):
                raise Unsafe("damaged")
            if not {"[Content_Types].xml", "xl/workbook.xml"} <= names:
                raise Unsafe("wrong_type")
            if any(map(_MACRO_PART.search, names)):
                raise Unsafe("macros")
    except Unsafe:
        raise
    except Exception:  # zipfile raises many kinds of error for a bad file
        raise Unsafe("damaged")


def _check_parts(content: bytes) -> None:
    """For the child, as this unpacks: each part is sound, and no type runs code."""
    with zipfile.ZipFile(io.BytesIO(content)) as package:
        for part in package.infolist():
            # zipfile stops at the declared size: one byte more shows the real one
            declared, part.file_size = part.file_size, part.file_size + 1
            with package.open(part) as data:
                if len(data.read(part.file_size)) != declared:
                    raise Unsafe("damaged")
        types = ElementTree.fromstring(package.read("[Content_Types].xml"))
    for element in types.iter():
        # The parsed value: in the bytes, a letter can be written in other ways
        kind = element.get("ContentType", "").lower()
        if any(word in kind for word in _MACRO_TYPES):
            raise Unsafe("macros")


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


def opened(content: bytes, type: DocumentType, max_pages: int) -> int:
    """Opens all of the file as the reader will, and counts its pages or tabs."""
    # Loaded here: the child limits its memory before the libraries come
    from app.reading import pdf, sheet

    try:
        if type == DocumentType.delivery_sheet:
            _check_parts(content)  # before openpyxl reads any of them
            tabs = sheet._tabs(content)
            pages = len(tabs)
            if pages > max_pages:
                raise Unsafe("too_many_pages")
            # The reader holds the joined text of all tabs at once: it has to fit
            _held = [sheet._hidden(tab) for tab in tabs]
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
