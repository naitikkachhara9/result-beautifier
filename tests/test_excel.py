from io import BytesIO

import pytest
from openpyxl import load_workbook

from result_beautifier.excel import export_excel
from result_beautifier.report import build_report


@pytest.mark.parametrize(
    ("decimals", "pattern"), [(0, "0"), (2, "0.00"), (4, "0.0000")]
)
def test_workbook_contains_numeric_data_and_notes(statement, decimals, pattern):
    report = build_report(statement)
    workbook = load_workbook(BytesIO(export_excel(report, decimals)))
    assert workbook.sheetnames == ["Expense Components", "Metrics QoQ YoY", "Footnotes"]
    metrics = workbook["Metrics QoQ YoY"]
    assert metrics["A1"].value == "Metric"
    assert metrics["B2"].value == 120
    assert metrics["B2"].number_format == pattern
    assert metrics["C2"].value == pytest.approx(20)
    assert workbook["Expense Components"]["B4"].value == -2
    assert workbook["Footnotes"]["A2"].value == statement["footnotes"][0]


def test_model_text_is_never_treated_as_excel_instructions(statement):
    statement["metrics"]["=1+2"] = {"Q1FY26": 10}
    statement["footnotes"] = ["=1+2", "https://example.org"]
    workbook = load_workbook(BytesIO(export_excel(build_report(statement))))
    metrics = workbook["Metrics QoQ YoY"]
    label = metrics.cell(metrics.max_row, 1)
    assert label.value == "=1+2"
    assert label.data_type == "s"
    assert workbook["Footnotes"]["A2"].data_type == "s"
    assert workbook["Footnotes"]["A3"].hyperlink is None


def test_sparse_quarter_workbook_preserves_blanks_and_numeric_yoy(statement):
    statement["metrics"]["Net Profit"] = {"Q1FY26": 15, "Q4FY25": 0}
    workbook = load_workbook(BytesIO(export_excel(build_report(statement))))
    metrics = workbook["Metrics QoQ YoY"]
    assert metrics["D1"].value == "Q1FY26 YoY %Δ"
    assert metrics["D2"].value == pytest.approx(25)
    profit = next(row for row in metrics.values if row[0] == "Net Profit")
    assert profit[1:] == (15, None, None, 0, None)
