"""Export numeric values without mixing in the preview's display strings."""

from io import BytesIO

import pandas as pd

from .financials import StatementError
from .report import Report


def export_excel(report: Report, decimals: int = 2) -> bytes:
    if report.issues:
        raise StatementError("Resolve outstanding reconciliation issues before export.")
    buffer = BytesIO()
    # Labels and notes can come directly from an untrusted uploaded statement.
    options = {"strings_to_formulas": False, "strings_to_urls": False}
    with pd.ExcelWriter(
        buffer, engine="xlsxwriter", engine_kwargs={"options": options}
    ) as writer:
        pattern = "0." + "0" * decimals if decimals else "0"
        number = writer.book.add_format({"num_format": pattern})
        sheets = [
            ("Expense Components", report.expenses),
            ("Metrics QoQ YoY", report.metrics),
        ]
        if report.checks is not None:
            sheets.append(("Reconciliation", report.checks))
        for name, frame in sheets:
            frame.to_excel(writer, sheet_name=name)
            sheet = writer.sheets[name]
            sheet.freeze_panes(1, 1)
            sheet.set_column(0, 0, 48)
            sheet.set_column(1, len(frame.columns), 20, number)

        notes = pd.DataFrame({"Footnotes": report.footnotes})
        notes.to_excel(writer, sheet_name="Footnotes", index=False)
        writer.sheets["Footnotes"].set_column(0, 0, 110)
    return buffer.getvalue()
