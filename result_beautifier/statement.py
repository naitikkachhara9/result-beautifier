"""Read the original cell strings, preserving column identity and source precision."""

import re
from dataclasses import dataclass
from datetime import date
from decimal import Decimal

from jsonschema import Draft202012Validator

from .financials import StatementError, quarter_map
from .prompts import LINE_ITEMS, SCHEMA

DIVISORS = {
    "rupees": Decimal(10000000),
    "thousands": Decimal(10000),
    "lakhs": Decimal(100),
    "millions": Decimal(10),
    "crores": Decimal(1),
    "billions": Decimal("0.01"),
}
# An absent row contributes nothing separately. A blank or illegible cell in a
# present row is different and must be reviewed. Require the published controls.
OPTIONAL = {
    "fx",
    "own_use",
    "associates",
    "joint_ventures",
    "exceptional",
    "materials",
    "purchases",
    "inventory",
}
VALIDATOR = Draft202012Validator(SCHEMA)
AMOUNT = re.compile(
    r"[+-]?(?:[0-9]+|[0-9]{1,3}(?:,[0-9]{3})+|[0-9]{1,2}(?:,[0-9]{2})+,[0-9]{3})(?:\.[0-9]+)?"
)


@dataclass
class Statement:
    unit: str
    basis: str
    quarters: dict[str, dict[str, Decimal]]
    notes: list[str]


def parse_amount(cell: str | None) -> Decimal:
    if cell is None:
        raise StatementError("Unreadable amount.")
    value = cell.strip().replace("−", "-")
    if value in {"-", "—", "–"}:
        return Decimal(0)
    if value.startswith("(") and value.endswith(")"):
        value = "-" + value[1:-1].strip()
    if not AMOUNT.fullmatch(value) or len(value) > 28:
        raise StatementError("Expected a signed amount in the original units.")
    return Decimal(value.replace(",", ""))


def fiscal_quarter(iso_date: str) -> str:
    try:
        end = date.fromisoformat(iso_date)
    except ValueError:
        raise StatementError("Quarter dates must use YYYY-MM-DD.") from None
    if (end.month, end.day) not in {(3, 31), (6, 30), (9, 30), (12, 31)}:
        raise StatementError(
            "Expected a quarter ending in March, June, September or December."
        )
    quarter = (end.month // 3 - 2) % 4 + 1
    year = end.year + (end.month != 3)
    return (
        f"Q{quarter}FY{year % 100:02d}"
        if 2000 <= year < 2100
        else f"Q{quarter}FY{year}"
    )


def read_statement(raw: dict) -> Statement:
    if not VALIDATOR.is_valid(raw):
        raise StatementError(
            "Incomplete table. Check the unit, columns and source rows."
        )
    unit = raw["unit"]
    if unit not in DIVISORS:
        raise StatementError("Confirm the original unit printed on the statement.")
    if raw["basis"] == "unknown":
        raise StatementError("Confirm whether the table is consolidated or standalone.")
    source = raw.get("_source", {})
    if source.get("consolidated_heading") and raw["basis"] != "consolidated":
        raise StatementError(
            "The selected page and the extracted reporting basis disagree."
        )
    cols = raw["columns"]
    if len(cols) > 32:
        raise StatementError("Select a single statement with at most 32 columns.")
    if any(c["kind"] == "unknown" for c in cols):
        raise StatementError(
            "Confirm which columns are quarterly and which are cumulative."
        )
    positions = {}
    for i, col in enumerate(cols):
        if col["kind"] != "quarter":
            continue
        label = fiscal_quarter(col["end_date"])
        if label in positions:
            raise StatementError(
                "Duplicate quarters. Check the quarter and year headings."
            )
        positions[label] = i
    order = quarter_map(list(positions))
    values = {label: {} for label in order.values()}
    for key in LINE_ITEMS:
        row = raw[key]
        if not row and key in OPTIONAL:
            for amounts in values.values():
                amounts[key] = Decimal(0)
            continue
        if len(row) != len(cols):
            raise StatementError(
                f"Check {key.replace('_', ' ')}. Expected {len(cols)} source cells, got {len(row)}."
            )
        for label, amounts in values.items():
            try:
                amounts[key] = parse_amount(row[positions[label]]) / DIVISORS[unit]
            except StatementError as exc:
                raise StatementError(
                    f"{label} · {key.replace('_', ' ')}. {exc}"
                ) from None

    # Apply the statement's operator to signed exceptional items exactly once.
    if raw["exceptional_effect"] == "unknown":
        raise StatementError(
            "Confirm the exceptional item treatment, or choose absent if the row is absent."
        )
    if raw["exceptional"] and raw["exceptional_effect"] not in ("subtract", "add"):
        raise StatementError("Confirm how exceptional items affect profit before tax.")
    if not raw["exceptional"] and raw["exceptional_effect"] in ("subtract", "add"):
        raise StatementError("The exceptional item row is missing.")
    if raw["exceptional_effect"] == "subtract":
        for amounts in values.values():
            amounts["exceptional"] *= -1

    page = (
        f"PDF page {source['page']} of {source['page_count']}"
        if source.get("page")
        else "Uploaded image"
    )
    if source.get("sample"):
        page = "Synthetic example"
    notes = [
        f"{page} · {raw['basis'].capitalize()} · Source amounts in INR {unit}.",
        f"Used {len(values)} quarterly columns. Excluded {len(cols) - len(values)} cumulative or annual columns.",
    ]
    if max(order) - 1 not in order or max(order) - 4 not in order:
        notes.append(
            "Some comparison quarters are missing. Check the source column headings."
        )
    absent = [k.replace("_", " ") for k in LINE_ITEMS if not raw[k]]
    if absent:
        notes.append("No separate amount added for " + ", ".join(absent) + ".")
    if source.get("edited"):
        notes.append("The source transcription was edited during review.")
    return Statement(unit, raw["basis"], values, notes)
