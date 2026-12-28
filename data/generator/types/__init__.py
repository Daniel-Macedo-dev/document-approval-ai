"""One module per document type, found by the entry point.

Each has generate(out, catalog): it writes out/<type>/pdf and out/<type>/truth and
returns the entries of arrival.json for its documents, in arrival order.
"""
