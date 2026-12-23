"""Financial calculations independent of the UI and model provider."""

import math
import re
from decimal import Decimal

import pandas as pd

COMPONENTS = [
    "Consumption of RM, components & services (2a)",
    "Purchase of stock-in-trade (2b)",
    "Changes in inventories (2c)",
    "Employee benefits (2d)",
    "Foreign-exchange loss / (gain) (2g)",
    "Other expenses (2h)",
]
CALCULATED = "Subtotal – Calculated Operating Expenses"
REPORTED = "Subtotal – As Reported “Total expenses”"
RECONCILED = "Subtotal – Reconciled Operating Expenses"
STATUS = "Reconciliation Status"


class StatementError(ValueError):
    """The model response cannot be compared reliably."""


def quarter_map(periods: list[str]) -> dict[int, str]:
    """Index by fiscal quarter, so Q1FY26 immediately follows Q4FY25."""
    if not isinstance(periods, list) or not periods:
        raise StatementError("The statement needs at least one quarterly period.")
    labels = {}
    for period in periods:
        match = re.fullmatch(r"Q([1-4])FY([0-9]{2}|[0-9]{4})", str(period))
        if not match:
            raise StatementError(
                "Expected quarterly labels such as Q1FY26. Check the date headings."
            )
        quarter, year = match.groups()
        fiscal_year = int(year) + (2000 if len(year) == 2 else 0)
        ordinal = fiscal_year * 4 + int(quarter)
        if ordinal in labels:
            raise StatementError(
                "Duplicate quarters found. Check standalone and consolidated columns."
            )
        labels[ordinal] = period
    return dict(sorted(labels.items(), reverse=True))


def _number(value: object) -> float:
    if value is None:
        return math.nan
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        try:
            if math.isfinite(value):
                return float(value)
        except OverflowError:
            pass
    raise StatementError(
        "A financial cell is not a valid number. Check the extracted values."
    )


def dict_to_dataframe(block: dict, periods: list[str]) -> pd.DataFrame:
    """Missing cells stay unavailable. Only an explicit numeric zero counts as zero."""
    if not isinstance(block, dict) or not block:
        raise StatementError("Missing expense components or financial metrics.")
    rows = {}
    for label, values in block.items():
        if (
            not isinstance(label, str)
            or not label.strip()
            or not isinstance(values, dict)
        ):
            raise StatementError(
                "Expected named financial rows with a value per quarter."
            )
        if values.keys() - set(periods):
            raise StatementError("A financial row contains an unrecognised period.")
        rows[label] = [_number(values.get(period)) for period in periods]
    return pd.DataFrame.from_dict(rows, orient="index", columns=periods).rename_axis(
        "Metric"
    )


def compute_qoq_yoy(df: pd.DataFrame, periods: list[str]) -> pd.DataFrame:
    """Only compare against the exact previous quarter or same quarter last year."""
    quarters = quarter_map(periods)
    columns = {}
    for ordinal, period in quarters.items():
        current = df[period]
        columns[period] = current
        for offset, label in ((1, "QoQ"), (4, "YoY")):
            if previous := quarters.get(ordinal - offset):
                base = df[previous].replace(0, math.nan)
                columns[f"{period} {label} %Δ"] = (current - base) / base * 100
    return pd.DataFrame(columns)


def reconcile_expenses(
    raw: pd.DataFrame, periods: list[str]
) -> tuple[pd.DataFrame, list[str]]:
    """Keep the component sum visible even when the reported figure takes precedence."""
    result = raw.reindex(
        index=[*COMPONENTS, CALCULATED, REPORTED, RECONCILED, STATUS],
        columns=periods,
    ).astype(object)
    notes = []
    for period in periods:
        components = result.loc[COMPONENTS, period]
        missing = components[components.isna()].index.tolist()
        reported = result.at[REPORTED, period]
        result.at[RECONCILED, period] = reported
        if missing:
            result.at[CALCULATED, period] = math.nan
            result.at[STATUS, period] = "INCOMPLETE"
            notes.append(
                f"{period}: Cannot verify expenses. Missing {', '.join(missing)}."
            )
            continue

        # Compare at the statement's two-decimal crore precision, including signed adjustments.
        total = sum(Decimal(str(value)) for value in components).quantize(
            Decimal("0.01")
        )
        result.at[CALCULATED, period] = float(total)
        if pd.isna(reported):
            result.at[RECONCILED, period] = float(total)
            result.at[STATUS, period] = "NOT REPORTED"
            notes.append(
                f"{period}: No reported subtotal. Using the component sum of ₹{total} crore."
            )
            continue

        difference = abs(total - Decimal(str(reported))).quantize(Decimal("0.01"))
        if difference:
            result.at[STATUS, period] = f"DIFF ₹ {difference}"
            notes.append(
                f"{period}: Components sum to ₹{total} crore. Using the reported ₹{reported:.2f} crore "
                f"(difference ₹{difference} crore). Check whether finance costs or depreciation are included."
            )
        else:
            result.at[STATUS, period] = "OK"
    return result, notes or [
        "All component sums match the extracted expense subtotals."
    ]
