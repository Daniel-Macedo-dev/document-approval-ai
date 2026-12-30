# Read the text of a PDF with PDFium

Status: accepted

## Context and problem statement

Every value of an invoice or a contract must be proved on the page: which page, and where. The reader also has to leave out text that a person cannot see, or it could reach the model. Both need each letter with its place, size and colour.

## Considered options

- pypdfium2, the Python binding of PDFium.
- Docling.
- PyMuPDF.
- pdfplumber.

## Decision outcome

pypdfium2 (BSD and Apache licences). Code takes the letters, joins them into words, and sets aside the hidden ones before anything else reads the page.

- Docling was tested as a PDF reader, to be used only if it did better ([TOOLS.md](../TOOLS.md)). It is not in the product. The repository does not hold the numbers of that comparison.
- PyMuPDF has the AGPL licence.
- pdfplumber would be a third PDF reader in the project.

What was measured: with the local model reading the text that this reader gives, 179 of 180 critical fields of 30 invented invoices are right ([EVALUATION.md](../EVALUATION.md#the-result-today)). This measures reader and model together, not the reader alone.

## Consequences

- The rules for hidden text are code of this project: white text on a light background, very small text and text outside the page ([RULES.md](../RULES.md)). Text hidden in other ways is not caught.
- There is no OCR. A page that is only a picture is not read, and check K8 says that not all pages were read.
- PDFium must not be used by two threads at once, so one lock holds each reading.
