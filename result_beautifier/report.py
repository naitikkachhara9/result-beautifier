"""Build the same report for the on-screen preview and the Excel download."""

from dataclasses import dataclass, field
from decimal import Decimal

import pandas as pd

from .financials import (
    CALCULATED,
    COMPONENTS,
    RECONCILED,
    REPORTED,
    STATUS,
    StatementError,
    compute_qoq_yoy,
    dict_to_dataframe,
    quarter_map,
    reconcile_expenses,
)
from .statement import Statement, read_statement


@dataclass
class Report:
    unit: str
    expenses: pd.DataFrame
    metrics: pd.DataFrame
    footnotes: list[str]
    checks: pd.DataFrame | None = None
    issues: list[str] = field(default_factory=list)


def build_report(payload: dict) -> Report:
    if "columns" in payload:
        return calculate_report(read_statement(payload))
    # Offline compatibility for previously saved, normalised reports.
    # The live extraction path requires raw columns.
    return _saved_report(payload)


def _saved_report(payload: dict) -> Report:
    if payload.get("unit") != "₹ Crores":
        raise StatementError(
            "Expected figures normalised to ₹ crores. Check the statement units."
        )
    periods = list(quarter_map(payload.get("periods")).values())
    source = payload.get("expense_components")
    if not isinstance(source, dict) or not source:
        raise StatementError("The response has no expense breakdown.")
    if source.keys() - {*COMPONENTS, REPORTED, CALCULATED, RECONCILED, STATUS}:
        raise StatementError(
            "Unrecognised expense rows. Check the statement against the expense checklist."
        )

    # Older prompts also returned reconciliation results. Always recompute them locally.
    inputs = {key: source[key] for key in [*COMPONENTS, REPORTED] if key in source}
    expenses, notes = reconcile_expenses(dict_to_dataframe(inputs, periods), periods)
    metrics = dict_to_dataframe(payload.get("metrics"), periods)
    if metrics.isna().all().any():
        raise StatementError(
            "A quarter has no financial metrics. Check the extracted periods."
        )

    # Do not silently change model-supplied profit or margin numbers.
    if "Total Expense" in metrics.index:
        for period in periods:
            expense = metrics.at["Total Expense", period]
            reconciled = expenses.at[RECONCILED, period]
            if (
                pd.notna(expense)
                and pd.notna(reconciled)
                and round(expense - reconciled, 2)
            ):
                notes.append(
                    f"{period}: Extracted Total Expense (₹{expense:.2f} crore) differs from "
                    f"reconciled expenses (₹{reconciled:.2f} crore). Verify profit and margins."
                )

    footnotes = payload.get("footnotes") or []
    if not isinstance(footnotes, list) or any(
        not isinstance(note, str) for note in footnotes
    ):
        raise StatementError("Expected footnotes as a list of text entries.")
    return Report(
        unit=payload["unit"],
        expenses=expenses,
        metrics=compute_qoq_yoy(metrics, periods),
        footnotes=list(dict.fromkeys(footnotes + notes)),
    )


def _margin(amount: Decimal, revenue: Decimal) -> float:
    return float(100 * amount / revenue) if revenue else float("nan")


def calculate_report(statement: Statement) -> Report:
    """Compute from the component rows and use the published figures as independent controls."""
    metrics, expenses, checks = {}, {}, {}
    issues = []
    amounts = (
        "materials",
        "purchases",
        "inventory",
        "employees",
        "fx",
        "other_expenses",
    )
    for period, raw in statement.quarters.items():
        operating = sum(raw[k] for k in amounts) + raw["own_use"]
        all_costs = operating + raw["finance"] + raw["depreciation"]
        sales = raw["revenue"]
        income = sales + raw["other_income"]
        op_profit = sales - operating
        pbt = (
            income
            - all_costs
            + raw["associates"]
            + raw["joint_ventures"]
            + raw["exceptional"]
        )
        profit = pbt - raw["tax"]
        metrics[period] = {
            "Revenue": float(sales),
            "Total Expense": float(operating),
            "Operating Profit": float(op_profit),
            "Operating Margin %": _margin(op_profit, sales),
            "Other Income": float(raw["other_income"]),
            "Depreciation/Amort.": float(raw["depreciation"]),
            "Finance Cost": float(raw["finance"]),
            "PBT": float(pbt),
            "Tax": float(raw["tax"]),
            "Net Profit": float(profit),
            "Net Margin %": _margin(profit, sales),
        }
        expenses[period] = {
            **{
                label: float(raw[key])
                for label, key in zip(COMPONENTS, amounts, strict=True)
            },
            "Own-use adjustments": float(raw["own_use"]),
            CALCULATED: float(operating),
            "Finance costs": float(raw["finance"]),
            "Depreciation and amortisation": float(raw["depreciation"]),
            "Calculated total expenses": float(all_costs),
            REPORTED: float(raw["expenses"]),
            STATUS: "OK" if all_costs == raw["expenses"] else "CHECK",
        }
        check = {
            "Associates / combined share": float(raw["associates"]),
            "Joint ventures (separate)": float(raw["joint_ventures"]),
            "Exceptional impact on PBT": float(raw["exceptional"]),
        }
        for label, computed, key in [
            ("Total income", income, "total_income"),
            ("Total expenses", all_costs, "expenses"),
            ("PBT", pbt, "pbt"),
            ("Net profit", profit, "pat"),
        ]:
            delta = computed - raw[key]
            check[f"{label} · reported"] = float(raw[key])
            check[f"{label} · calculated"] = float(computed)
            check[f"{label} · difference"] = float(delta)
            if delta:
                issues.append(f"{period} · {label} differs by ₹{delta:+f} crore.")
        checks[period] = check
    notes = statement.notes + [
        "Total Expense in the metrics table excludes depreciation and finance costs. The expense check includes both.",
        "Profit includes signed associate, joint venture and exceptional items. Net profit is before owner attribution.",
    ]
    return Report(
        unit="₹ Crores",
        expenses=pd.DataFrame(expenses).rename_axis("Metric"),
        metrics=compute_qoq_yoy(
            pd.DataFrame(metrics).rename_axis("Metric"), list(metrics)
        ),
        footnotes=notes,
        checks=pd.DataFrame(checks).rename_axis("Check"),
        issues=issues,
    )
