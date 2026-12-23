import pandas as pd
import pytest

from result_beautifier.financials import (
    compute_qoq_yoy,
    dict_to_dataframe,
    reconcile_expenses,
)

REPORTED = "Subtotal – As Reported “Total expenses”"
CALCULATED = "Subtotal – Calculated Operating Expenses"
STATUS = "Reconciliation Status"


def test_five_consecutive_quarters():
    periods = ["Q1FY26", "Q4FY25", "Q3FY25", "Q2FY25", "Q1FY25"]
    df = pd.DataFrame([[120, 100, 90, 80, 96]], index=["Revenue"], columns=periods)
    result = compute_qoq_yoy(df, periods)
    assert list(result.columns[:3]) == ["Q1FY26", "Q1FY26 QoQ %Δ", "Q1FY26 YoY %Δ"]
    assert result.loc["Revenue", "Q1FY26 QoQ %Δ"] == pytest.approx(20)
    assert result.loc["Revenue", "Q1FY26 YoY %Δ"] == pytest.approx(25)


def test_zero_base_is_unavailable():
    periods = ["Q2FY26", "Q1FY26"]
    result = compute_qoq_yoy(pd.DataFrame([[10, 0]], columns=periods), periods)
    assert pd.isna(result.loc[0, "Q2FY26 QoQ %Δ"])


def test_signed_components_and_matching_totals(statement):
    periods = statement["periods"]
    raw = dict_to_dataframe(statement["expense_components"], periods)
    result, notes = reconcile_expenses(raw, periods)
    assert list(result.loc[CALCULATED]) == [80, 67, 64]
    assert list(result.loc[STATUS]) == ["OK"] * 3
    assert len(notes) == 1


def test_reported_total_wins_and_difference_is_recorded(statement):
    periods = statement["periods"]
    statement["expense_components"][REPORTED]["Q1FY26"] = 80.01
    raw = dict_to_dataframe(statement["expense_components"], periods)
    result, notes = reconcile_expenses(raw, periods)
    assert result.loc[CALCULATED, "Q1FY26"] == 80
    assert result.loc["Subtotal – Reconciled Operating Expenses", "Q1FY26"] == 80.01
    assert result.loc[STATUS, "Q1FY26"].startswith("DIFF")
    assert "0.01" in notes[0]


def test_three_column_filing_uses_same_quarter_last_year(statement):
    periods = statement["periods"]
    raw = dict_to_dataframe(statement["metrics"], periods)
    result = compute_qoq_yoy(raw, periods)
    assert list(result.columns) == [
        "Q1FY26",
        "Q1FY26 QoQ %Δ",
        "Q1FY26 YoY %Δ",
        "Q4FY25",
        "Q1FY25",
    ]
    assert result.loc["Revenue", "Q1FY26 QoQ %Δ"] == pytest.approx(20)
    assert result.loc["Revenue", "Q1FY26 YoY %Δ"] == pytest.approx(25)
    assert "Q4FY25 QoQ %Δ" not in result
    assert list(raw.columns) == periods


def test_no_intervening_quarters_are_invented():
    periods = ["Q2FY25", "Q2FY2026", "Q4FY25"]
    raw = pd.DataFrame([[80, 120, 90]], columns=periods)
    result = compute_qoq_yoy(raw, periods)
    assert list(result.columns) == ["Q2FY2026", "Q2FY2026 YoY %Δ", "Q4FY25", "Q2FY25"]
    assert result.loc[0, "Q2FY2026 YoY %Δ"] == pytest.approx(50)


def test_missing_current_value_is_not_a_hundred_percent_decline():
    periods = ["Q2FY26", "Q1FY26"]
    raw = dict_to_dataframe({"Revenue": {"Q1FY26": 120}}, periods)
    result = compute_qoq_yoy(raw, periods)
    assert pd.isna(result.loc["Revenue", "Q2FY26"])
    assert pd.isna(result.loc["Revenue", "Q2FY26 QoQ %Δ"])


@pytest.mark.parametrize("periods", [[], ["Q5FY26"], ["FY26"], ["Q4FY25", "Q4FY2025"]])
def test_invalid_or_duplicate_quarters_are_rejected(periods):
    with pytest.raises(ValueError):
        compute_qoq_yoy(pd.DataFrame(columns=periods), periods)


def test_missing_reported_row_never_overwrites_component_sum(statement):
    periods = statement["periods"]
    del statement["expense_components"][REPORTED]
    raw = dict_to_dataframe(statement["expense_components"], periods)
    result, notes = reconcile_expenses(raw, periods)
    assert result.loc[CALCULATED, "Q1FY26"] == 80
    assert pd.isna(result.loc[REPORTED, "Q1FY26"])
    assert result.loc[STATUS, "Q1FY26"] == "NOT REPORTED"
    assert any("Q1FY26" in note for note in notes)


def test_incomplete_components_cannot_pass_reconciliation(statement):
    periods = statement["periods"]
    del statement["expense_components"]["Other expenses (2h)"]["Q1FY26"]
    raw = dict_to_dataframe(statement["expense_components"], periods)
    result, notes = reconcile_expenses(raw, periods)
    assert result.loc[STATUS, "Q1FY26"] == "INCOMPLETE"
    assert pd.isna(result.loc[CALCULATED, "Q1FY26"])
    assert "Other expenses" in notes[0]
