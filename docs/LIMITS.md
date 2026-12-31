# What 1.0 does not do

All data is fictitious. The measured numbers are in [EVALUATION.md](EVALUATION.md).

- **Invoices:** in an invoice of several pages, the model can leave out one whole page. Nothing on the screen says so, and a subtotal can then stand as the total.
- **Contracts in another layout:** the model can show an older contract number or the other party's CNPJ as sure. A change of all prices in one sentence, such as a general discount, is not noticed.
- **Contracts and amendments:** amendments are not read and go to review, with their checks marked as not made. A price has its page, but no clause. The marks for contracts are missed ([see the result](EVALUATION.md#the-result-today)).
- **Sheet columns:** a wrong column proposal cannot be corrected. The sheet is sent back, rejected or passed on with a reason. A confirmation cannot be undone or replaced, and holds for later sheets of that supplier with the same titles.
- **Sheet values:** the CNPJ is not read, and a number or order inside a sentence is not taken (see [why marks are missed](EVALUATION.md#why-the-marked-lines-of-sheets-and-contracts-are-missed)). A second order number in an unusual place can be missed.
- **Sheet page and size:** the page shows the lines read and the download, not the whole spreadsheet beside the letters. A sheet with many thousand lines makes the later checks of every document slow.
- **Hidden text:** in a PDF it is caught when white, very small or off the page; in a sheet, when its tab, row or column is hidden. Other ways are not caught. There is no OCR.
- **Not built:** there is no Metrics page and no screen to search the policies. Code writes the text that explains a case, in Portuguese. The version written by the model is switched off.
- **Not tested:** no set of documents made to attack it, and no exam on documents never seen. A few test documents carry an order to approve.
