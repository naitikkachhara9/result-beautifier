import pandas as pd
import pytest

from result_beautifier.financials import (
    CALCULATED,
    RECONCILED,
    REPORTED,
    STATUS,
    StatementError,
)
from result_beautifier.report import build_report


def test_report_orders_both_tables_by_fiscal_quarter(statement):
    statement["periods"].reverse()
    report = build_report(statement)
    assert list(report.expenses.columns) == ["Q1FY26", "Q4FY25", "Q1FY25"]
    assert report.metrics.columns[0] == "Q1FY26"
    assert report.metrics.loc["Revenue", "Q1FY26 YoY %Δ"] == pytest.approx(25)


def test_explicit_zero_is_different_from_unreported(statement):
    statement["expense_components"][REPORTED]["Q1FY26"] = 0
    statement["expense_components"][REPORTED]["Q4FY25"] = None
    report = build_report(statement)
    assert report.expenses.at[RECONCILED, "Q1FY26"] == 0
    assert report.expenses.at[STATUS, "Q1FY26"].startswith("DIFF")
    assert report.expenses.at[RECONCILED, "Q4FY25"] == 67
    assert pd.isna(report.expenses.at[REPORTED, "Q4FY25"])
    assert any("Verify profit" in note for note in report.footnotes)


def test_no_fabricated_total_when_both_sources_incomplete(statement):
    del statement["expense_components"][REPORTED]
    del statement["expense_components"]["Purchase of stock-in-trade (2b)"]
    report = build_report(statement)
    assert report.expenses.loc[RECONCILED].isna().all()
    assert (report.expenses.loc[STATUS] == "INCOMPLETE").all()


def test_model_supplied_checks_are_not_used(statement):
    statement["expense_components"][CALCULATED] = {"Q1FY26": 999}
    statement["expense_components"][STATUS] = {"Q1FY26": "incorrect"}
    report = build_report(statement)
    assert report.expenses.at[CALCULATED, "Q1FY26"] == 80
    assert report.expenses.at[STATUS, "Q1FY26"] == "OK"


@pytest.mark.parametrize(
    "value", ["₹50", "N/A", float("inf"), float("nan"), True, {}, []]
)
def test_rejects_malformed_numbers(statement, value):
    statement["metrics"]["Revenue"]["Q1FY26"] = value
    with pytest.raises(StatementError, match="number"):
        build_report(statement)


@pytest.mark.parametrize(
    ("key", "value"),
    [
        ("unit", "₹ Lakhs"),
        ("periods", "Q1FY26"),
        ("expense_components", {}),
        ("expense_components", {"Mystery line": {"Q4FY25": 1}}),
        ("metrics", {}),
        ("metrics", {"Revenue": {"Q3FY25": 1}}),
        ("metrics", {"Revenue": []}),
        ("metrics", {"Revenue": {"Q1FY26": None}}),
        ("footnotes", "one note"),
    ],
)
def test_rejects_unusable_statements(statement, key, value):
    statement[key] = value
    with pytest.raises(StatementError):
        build_report(statement)
