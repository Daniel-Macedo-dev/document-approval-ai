"""Writes the whole set: python -m generator --out <folder>."""

import argparse
import importlib
import pkgutil
from pathlib import Path

import pypdfium2
from weasyprint import HTML

from generator import common, types
from generator.types import delivery_sheets


def pictures(out: Path) -> None:
    """A PNG and a text file per page, and a PNG per tab of a spreadsheet."""
    for folder in ("pictures", "text"):
        (out / folder).mkdir(parents=True, exist_ok=True)
    for pdf in sorted(out.glob("*/pdf/*.pdf")):
        for number, page in enumerate(pypdfium2.PdfDocument(pdf), start=1):
            name = f"{pdf.stem}-p{number}"
            page.render(scale=1.3).to_pil().save(out / "pictures" / f"{name}.png")
            text = page.get_textpage().get_text_bounded()
            (out / "text" / f"{name}.txt").write_text(text, encoding="utf-8")
    for xlsx in sorted(out.glob("*/xlsx/*.xlsx")):
        for number, grid in enumerate(delivery_sheets.preview(xlsx), start=1):
            page = pypdfium2.PdfDocument(HTML(string=grid).write_pdf())[0]
            name = f"{xlsx.stem}-t{number}"
            page.render(scale=1.3).to_pil().save(out / "pictures" / f"{name}.png")


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--out", type=Path, required=True)
    out: Path = parser.parse_args().out

    catalog = common.catalog()
    for table, rows in common.reference_tables(catalog).items():
        common.write_json(out / "reference" / f"{table}.json", rows)

    arrival = []
    for found in sorted(pkgutil.iter_modules(types.__path__), key=lambda m: m.name):
        module = importlib.import_module(f"{types.__name__}.{found.name}")
        arrival += module.generate(out, catalog)
    common.write_json(out / "reference" / "arrival.json", arrival)
    pictures(out)


if __name__ == "__main__":
    main()
