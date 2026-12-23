from decimal import Decimal

import pytest

from result_beautifier.documents import page_score, prepare_document
from result_beautifier.excel import export_excel
from result_beautifier.financials import StatementError
from result_beautifier.report import build_report
from result_beautifier.statement import fiscal_quarter, parse_amount


@pytest.mark.parametrize(
    ("value", "amount"),
    [("1,23,450.20", "123450.2"), ("(5,001)", "-5001"), ("−4.2", "-4.2"), ("—", "0")],
)
def test_amount(value, amount):
    assert parse_amount(value) == Decimal(amount)


@pytest.mark.parametrize("value", [None, "", "23,41", "1,2.3", "2.1.3", "(−5)", "NaN"])
def test_malformed_number(value):
    with pytest.raises(StatementError):
        parse_amount(value)


@pytest.mark.parametrize(
    ("end", "expected"),
    [
        ("2026-03-31", "Q4FY26"),
        ("2026-06-30", "Q1FY27"),
        ("2026-09-30", "Q2FY27"),
        ("2026-12-31", "Q3FY27"),
    ],
)
def test_indian_quarter(end, expected):
    assert fiscal_quarter(end) == expected


def test_financial_adjustments(raw):
    raw["unit"] = "millions"
    raw["associates"] = ["(2)", "1", "1"]
    raw["joint_ventures"] = ["1", "-", "-"]
    raw["exceptional"] = ["3", "-", "-"]
    raw["exceptional_effect"] = "subtract"
    raw["own_use"] = ["(1)", "-", "-"]
    raw["expenses"][0] = "84.5"
    raw["pbt"] = ["33", "30", "29"]
    raw["pat"] = ["24", "22.75", "22"]
    report = build_report(raw)
    assert not report.issues
    assert report.metrics.at["Revenue", "Q1FY26"] == 12
    assert report.metrics.at["Total Expense", "Q1FY26"] == 7.9
    assert report.metrics.at["Operating Profit", "Q1FY26"] == 4.1
    assert report.metrics.at["Net Profit", "Q1FY26"] == 2.4
    assert report.metrics.at["Net Margin %", "Q1FY26"] == 20


def test_ignore_year_and_interim_with_same_end_dates(raw):
    from result_beautifier.prompts import LINE_ITEMS

    raw["columns"].extend(
        [
            {"end_date": "2025-03-31", "kind": "year"},
            {"end_date": "2025-06-30", "kind": "interim"},
        ]
    )
    for k in LINE_ITEMS:
        if raw[k]:
            raw[k].extend(["99999", None])
    r = build_report(raw)
    assert list(r.expenses.columns) == ["Q1FY26", "Q4FY25", "Q1FY25"]
    assert r.metrics.at["Revenue", "Q1FY26 YoY %Δ"] == 25


@pytest.mark.parametrize(
    "row", ["total_income", "expenses", "pbt", "pat", "other_income"]
)
def test_wrong_amount_prevents_export(raw, row):
    raw[row][0] = "0.01"
    r = build_report(raw)
    assert r.issues
    with pytest.raises(StatementError):
        export_excel(r)


@pytest.mark.parametrize(
    "key,value",
    [
        ("unit", "unknown"),
        ("basis", "unknown"),
        ("tax", ["1"]),
        ("employees", [None, "10", "10"]),
        ("columns", []),
    ],
)
def test_invalid_source(raw, key, value):
    raw[key] = value
    with pytest.raises(StatementError):
        build_report(raw)


def test_pdf_selection():
    text = " financial results for quarter ended Revenue Income Expenses " + (
        "12345 " * 100
    )
    assert page_score("Consolidated" + text) > page_score("Standalone" + text)
    assert page_score("Statement of cash flows" + text)[0] == 0


def test_invalid_pdf(pdf_bytes):
    with pytest.raises(StatementError):
        prepare_document(b"%PDF", "application/pdf")
    with pytest.raises(StatementError):
        prepare_document(pdf_bytes, "application/pdf", 2)


@pytest.mark.parametrize(
    ("unit", "printed"),
    [
        ("rupees", "1,00,00,000"),
        ("thousands", "10,000"),
        ("lakhs", "100"),
        ("millions", "10"),
        ("crores", "1"),
        ("billions", "0.01"),
    ],
)
def test_same_crore_in_different_units(raw, unit, printed):
    from result_beautifier.statement import read_statement

    raw["unit"] = unit
    raw["revenue"][0] = printed
    assert read_statement(raw).quarters["Q1FY26"]["revenue"] == 1


def test_exceptional_gain(raw):
    raw["exceptional_effect"] = "add"
    raw["exceptional"] = ["2", "-", "-"]
    raw["pbt"][0] = "38"
    raw["pat"][0] = "29"
    assert not build_report(raw).issues


def test_invalid_basis(raw):
    raw["_source"] = {"consolidated_heading": True}
    raw["basis"] = "standalone"
    with pytest.raises(StatementError):
        build_report(raw)


def test_no_model_metrics_or_control_override(raw):
    raw["metrics"] = {"Net Profit": {"Q1FY26": 777}}
    assert build_report(raw).metrics.at["Net Profit", "Q1FY26"] == 27
    raw["pat"][0] = "777"
    with pytest.raises(StatementError):
        export_excel(build_report(raw))


def test_unknown_exception_treatment(raw):
    raw["exceptional_effect"] = "unknown"
    with pytest.raises(StatementError):
        build_report(raw)


def test_unknown_and_absent_are_distinct(raw):
    raw["fx"] = [None, None, None]
    with pytest.raises(StatementError):
        build_report(raw)


def test_dont_round_before_summing(raw):
    raw["materials"][0] = "42.995"
    raw["purchases"][0] = "7.005"
    assert not build_report(raw).issues
