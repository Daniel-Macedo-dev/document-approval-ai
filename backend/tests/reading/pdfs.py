"""Small PDFs built in the tests, and a small invoice on one of them."""

import ctypes
import io
from dataclasses import dataclass

import pypdfium2
import pypdfium2.raw as pdfium_c

WHITE = (255, 255, 255)
BLACK = (0, 0, 0)
NAVY = (19, 49, 92)


@dataclass
class Write:
    x: float
    y: float
    words: str
    size: float = 10
    colour: tuple[int, int, int] = BLACK
    scale: float = 1
    mode: int = pdfium_c.FPDF_TEXTRENDERMODE_FILL
    outline: tuple[int, int, int] = BLACK


@dataclass
class Box:
    x: float
    y: float
    width: float
    height: float
    colour: tuple[int, int, int] = NAVY
    border: float = 0  # above zero, only a frame of this width is filled
    alpha: int = 255


def _rectangle(path: pdfium_c.FPDF_PAGEOBJECT, box: Box, inset: float) -> None:
    left, bottom = box.x + inset, box.y + inset
    right, top = box.x + box.width - inset, box.y + box.height - inset
    pdfium_c.FPDFPath_MoveTo(path, left, bottom)
    for x, y in ((right, bottom), (right, top), (left, top)):
        pdfium_c.FPDFPath_LineTo(path, x, y)
    pdfium_c.FPDFPath_Close(path)


def make_pdf(*pages: list[Write | Box]) -> bytes:
    document = pypdfium2.PdfDocument.new()
    for items in pages:
        page = document.new_page(595, 842)
        for item in items:
            if isinstance(item, Write):
                obj = pdfium_c.FPDFPageObj_NewTextObj(
                    document.raw, b"Helvetica", item.size
                )
                raw = ctypes.create_string_buffer(
                    (item.words + "\0").encode("utf-16-le")
                )
                pdfium_c.FPDFText_SetText(
                    obj, ctypes.cast(raw, pdfium_c.FPDF_WIDESTRING)
                )
                pdfium_c.FPDFPageObj_Transform(
                    obj, item.scale, 0, 0, item.scale, item.x, item.y
                )
                pdfium_c.FPDFTextObj_SetTextRenderMode(obj, item.mode)
                pdfium_c.FPDFPageObj_SetStrokeColor(obj, *item.outline, 255)
            else:
                obj = pdfium_c.FPDFPageObj_CreateNewPath(item.x, item.y)
                _rectangle(obj, item, 0)
                if item.border:
                    _rectangle(obj, item, item.border)
                pdfium_c.FPDFPath_SetDrawMode(obj, pdfium_c.FPDF_FILLMODE_ALTERNATE, 0)
            alpha = item.alpha if isinstance(item, Box) else 255
            pdfium_c.FPDFPageObj_SetFillColor(obj, *item.colour, alpha)
            pdfium_c.FPDFPage_InsertObject(page.raw, obj)
        pdfium_c.FPDFPage_GenerateContent(page.raw)
    buffer = io.BytesIO()
    document.save(buffer)
    return buffer.getvalue()


def _row(y: float, *cells: str) -> list[Write | Box]:
    columns = (40, 110, 300, 390, 480)
    return [Write(x, y, cell) for x, cell in zip(columns, cells, strict=True)]


def invoice_page() -> list[Write | Box]:
    first = _row(680, "P-204", "Flange usinada", "36 cx", "18,9000", "680,40")
    first.insert(2, Write(110, 668, "modelo pesado"))
    return [
        Write(40, 800, "Fornecedor Exemplo Ltda."),
        Write(40, 785, "CNPJ 00.000.014/0001-00"),
        Write(40, 770, "NOTA 000123"),
        Write(300, 770, "Emitida em 17/11/2026"),
        Write(40, 750, "Cliente CNPJ 11.111.111/0001-11"),
        Write(40, 735, "Pedido PO-4471"),
        Write(300, 735, "Vencimento 17/12/2026"),
        *_row(700, "Codigo", "Descricao", "Qtde", "Unitario", "Total"),
        *first,
        *_row(650, "AR-10", "Arruela lisa", "1.200", "0,50", "600,00"),
        Write(390, 610, "Total R$ 1.280,40"),
    ]


def answer(**changed: object) -> dict[str, object]:
    """What a model that reads invoice_page right answers."""
    lines = [
        {
            "item": "P-204",
            "description": "Flange usinada modelo pesado",
            "quantity": "36 cx",
            "unit_price": "18,9000",
            "line_total": "680,40",
        },
        {
            "item": "AR-10",
            "description": "Arruela lisa",
            "quantity": "1.200",
            "unit_price": "0,50",
            "line_total": "600,00",
        },
    ]
    return {
        "number": "000123",
        "supplier_name": "Fornecedor Exemplo Ltda.",
        "supplier_cnpj": "00.000.014/0001-00",
        "recipient_cnpj": "11.111.111/0001-11",
        "issue_date": "17/11/2026",
        "due_dates": ["17/12/2026"],
        "order_numbers": ["PO-4471"],
        "freight": None,
        "other_charges": None,
        "taxes": None,
        "discount": None,
        "total": "1.280,40",
        "lines": lines,
    } | changed
