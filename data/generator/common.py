"""What every document type shares: JSON, Brazilian formats and the catalog."""

import json
from datetime import UTC, date, datetime
from decimal import ROUND_HALF_UP, Decimal
from pathlib import Path
from typing import Any

DATA = Path(__file__).parents[1]
SEED = 20261001
CREATED = datetime(2026, 1, 1, tzinfo=UTC)  # fixed, so that two runs are equal
COLUMNS = {
    "suppliers": "cnpj name status",
    "purchase_orders": "number supplier_cnpj status total",
    "order_lines": "order_number item description quantity unit_price",
    "receipts": "order_number item quantity received_on",
    "contract_terms": "supplier_cnpj contract_number amendment_number item max_price "
    "valid_from valid_until payment_term_days clause page",
}


def read_json(path: Path) -> Any:
    return json.loads(path.read_text(encoding="utf-8"))


def write_json(path: Path, content: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    text = json.dumps(content, ensure_ascii=False, indent=2)
    path.write_text(text + "\n", encoding="utf-8", newline="\n")


def money(quantity: str, price: str) -> str:
    product = Decimal(quantity) * Decimal(price)
    return str(product.quantize(Decimal("0.01"), ROUND_HALF_UP))


def br_number(value: str, places: int) -> str:
    return f"{Decimal(value):,.{places}f}".translate(str.maketrans(",.", ".,"))


def br_price(value: str) -> str:
    """At least two decimal places, more when the price has them."""
    return br_number(value, max(2, len(value.partition(".")[2])))


def br_date(value: str) -> str:
    return date.fromisoformat(value).strftime("%d/%m/%Y")


def br_cnpj(cnpj: str) -> str:
    return f"{cnpj[:2]}.{cnpj[2:5]}.{cnpj[5:8]}/{cnpj[8:12]}-{cnpj[12:]}"


def catalog() -> dict[str, Any]:
    """catalog.json, with each series of items written out."""
    data: dict[str, Any] = read_json(DATA / "catalog.json")
    for code, series in data["series"].items():
        lines = []
        for n in range(1, series["count"] + 1):
            item = f"{code}-{n:03}"
            data["items"][item] = f"{series['description']}, tam. {n}"
            price = Decimal(series["price"]) + n * Decimal(series["step"])
            lines.append([item, str(10 * (1 + n % 4)), str(price)])
        data["series"][code] = lines
    for order in data["orders"]:
        if "series" in order:
            order["lines"] = data["series"][order["series"]]
    for contract in data["contracts"]:
        if "series" in contract:  # [code, first, last]: a run of the series
            code, first, last = contract["series"]
            run = data["series"][code][first - 1 : last]
            prices = {item: price for item, _, price in run}
            contract["items"] = contract.get("items", {}) | prices
    return data


def reference_tables(data: dict[str, Any]) -> dict[str, list[dict[str, Any]]]:
    """The ERP tables and the approved contract prices."""
    tables: dict[str, list[dict[str, Any]]] = {name: [] for name in COLUMNS}

    def add(table: str, *values: Any) -> None:
        columns = COLUMNS[table].split()
        tables[table].append(dict(zip(columns, values, strict=True)))

    for row in data["suppliers"]:
        add("suppliers", row["cnpj"], row["name"], row["status"])
    for order in data["orders"]:
        number, lines = order["number"], order["lines"]
        total = sum(Decimal(money(quantity, price)) for _, quantity, price in lines)
        status = order.get("status", "open")
        add("purchase_orders", number, order["supplier"], status, str(total))
        for item, quantity, price in lines:
            add("order_lines", number, item, data["items"][item], quantity, price)
        everything = {item: quantity for item, quantity, _ in lines}
        for item, quantity in order.get("received", everything).items():
            add("receipts", number, item, quantity, data["received_on"])
    for contract in data["contracts"]:
        amendment = contract.get("amendment", 0)
        head = (contract["supplier"], contract["number"], amendment)
        validity = (contract["from"], contract["until"], contract["term"])
        for position, (item, price) in enumerate(contract["items"].items(), start=1):
            clause = f"{1 if amendment else 4}.{position}"
            add("contract_terms", *head, item, price, *validity, clause, 2)
    return tables
