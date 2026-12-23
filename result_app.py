"""Streamlit entry point for Result Beautifier."""

import json
import os
from datetime import datetime
from pathlib import Path

import pandas as pd
import streamlit as st

from result_beautifier.documents import prepare_document
from result_beautifier.excel import export_excel
from result_beautifier.extraction import ExtractionError, extract_document
from result_beautifier.financials import StatementError
from result_beautifier.prompts import (
    JSON_INSTRUCTIONS,
    LINE_ITEMS,
    MASTER_PROMPT,
    UNITS,
)
from result_beautifier.report import Report, build_report
from result_beautifier.statement import VALIDATOR


def format_numeric(frame: pd.DataFrame, decimals: int) -> pd.DataFrame:
    def display(value):
        if pd.isna(value):
            return "N/A"
        return value if isinstance(value, str) else f"{value:.{decimals}f}"

    return frame.map(display)


def show_report(report: Report, decimals: int) -> None:
    st.subheader("Reconciliation")
    st.caption(report.footnotes[0])
    if "Some comparison quarters" in " ".join(report.footnotes):
        st.warning(
            "Missing comparison quarters. Confirm the dates and column types in the source table."
        )
    if report.issues:
        st.error("Export paused. Check the listed differences against the statement.")
        for issue in report.issues:
            st.text(issue)
    else:
        st.success(
            f"All four totals match across {len(report.expenses.columns)} quarters."
        )
    with st.expander(
        "Published and calculated amounts in ₹ crore", expanded=bool(report.issues)
    ):
        st.dataframe(format_numeric(report.checks, max(2, decimals)), width="stretch")
    if report.issues:
        return
    st.subheader("Key metrics and changes")
    st.caption(
        "Amounts in ₹ crore. Total Expense excludes finance costs and depreciation. Growth columns show relative changes in percent."
    )
    st.dataframe(format_numeric(report.metrics, decimals), width="stretch")
    st.subheader("Expense components")
    st.dataframe(format_numeric(report.expenses, decimals), width="stretch")
    for note in report.footnotes[1:]:
        st.text(f"• {note}")
    st.caption(
        "Confirm the units and quarter headings against the source. Matching totals cannot detect every transcription error."
    )
    st.download_button(
        "Download Excel",
        data=export_excel(report, decimals),
        file_name=f"result_beautifier_{datetime.now():%Y%m%d_%H%M%S}.xlsx",
        mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        on_click="ignore",
    )


def clear_report():
    st.session_state.pop("source", None)
    st.session_state.pop("transcription", None)
    st.session_state.revision = st.session_state.get("revision", 0) + 1


def reset_upload():
    clear_report()
    st.session_state.pop("manual_page", None)


def review(raw: dict) -> dict:
    """Work from the original response every rerun. Edits never require another request."""
    if not VALIDATOR.is_valid(raw) or not 1 <= len(raw["columns"]) <= 32:
        raise StatementError(
            "No complete table returned. Check the selected page and retry."
        )
    size = len(raw["columns"])
    if any(len(raw[k]) not in (0, size) for k in LINE_ITEMS):
        raise StatementError("A row is misaligned. Retry with a clearer table.")
    updated = raw.copy()
    revision = st.session_state.get("revision", 0)
    with st.expander("Review or correct the source table"):
        st.caption(
            "Use the original units. Keep columns in page order. Use a dash for a printed zero, and leave an entire row empty only if absent. Edits recalculate locally."
        )
        for col, (key, label, choices) in zip(
            st.columns(3),
            [
                ("unit", "Printed unit", UNITS),
                ("basis", "Basis", ("consolidated", "standalone", "unknown")),
                (
                    "exceptional_effect",
                    "Exceptional items",
                    ("add", "subtract", "absent", "unknown"),
                ),
            ],
            strict=True,
        ):
            updated[key] = col.selectbox(
                label, choices, index=choices.index(raw[key]), key=f"{revision}_{key}"
            )
        st.caption(
            "Dates use YYYY-MM-DD. Column types are quarter, interim or year. Only quarters enter the report."
        )
        table = pd.DataFrame(
            {
                f"Column {i + 1}": [
                    col["end_date"],
                    col["kind"],
                    *[raw[k][i] if raw[k] else "" for k in LINE_ITEMS],
                ]
                for i, col in enumerate(raw["columns"])
            },
            index=["end_date", "kind", *LINE_ITEMS],
        )
        edited = st.data_editor(
            table, width="stretch", key=f"source_{revision}", disabled=["_index"]
        )
        updated["columns"] = [
            {"end_date": v["end_date"], "kind": v["kind"]} for _, v in edited.items()
        ]
        for k in LINE_ITEMS:
            row = [
                None if pd.isna(v) or not v.strip() else v.strip()
                for v in edited.loc[k]
            ]
            updated[k] = [] if not raw[k] and not any(row) else row
    if updated != raw:
        updated["_source"] = {**raw.get("_source", {}), "edited": True}
    return updated


def main():
    st.set_page_config(page_title="Result Beautifier", page_icon="📊", layout="wide")
    st.sidebar.header("Settings")
    key = (
        st.sidebar.text_input(
            "Google Gemini API Key",
            type="password",
            help="Leave blank to use GOOGLE_API_KEY.",
        ).strip()
        or os.getenv("GOOGLE_API_KEY", "").strip()
    )
    model = st.sidebar.selectbox(
        "Gemini Model",
        ["gemini-3.5-flash-lite", "gemini-3.8-flash"],
        accept_new_options=True,
    )
    decimals = st.sidebar.number_input(
        "Decimals (Excel)", min_value=0, max_value=6, value=2
    )
    st.title("📊 Result Beautifier")
    st.caption(
        "Compare Indian quarterly results. Only the selected page image and transcription prompt go to Google Gemini when you select Extract."
    )
    if st.toggle("Try sample results without an API key", on_change=reset_upload):
        st.info(
            "Synthetic example · Revenue rose 20% quarter over quarter and 25% year over year. Try changing a value to test the checks."
        )
        path = Path(__file__).parent / "examples" / "source_table.json"
        raw = json.loads(path.read_text(encoding="utf-8"))
    else:
        uploaded = st.file_uploader(
            "Upload results image/PDF",
            type=["png", "jpg", "jpeg", "pdf"],
            on_change=reset_upload,
        )
        if uploaded is not None:
            page = None
            if uploaded.type == "application/pdf":
                page = st.number_input(
                    "PDF page (leave blank to detect)",
                    min_value=1,
                    value=None,
                    step=1,
                    key="manual_page",
                    on_change=clear_report,
                )
            if "source" not in st.session_state:
                st.session_state.source = prepare_document(
                    uploaded.getvalue(), uploaded.type, page
                )
            source = st.session_state.source
            title = (
                f"Preview · page {source.page} of {source.page_count}"
                if source.page
                else "Preview image"
            )
            with st.expander(title):
                st.image(source.data, width="stretch")
        with st.expander("Show / Edit Prompt"):
            prompt = st.text_area("Transcription prompt", MASTER_PROMPT, height=320)
            st.code(JSON_INSTRUCTIONS, language=None, wrap_lines=True)
        if st.button("Extract quarterly results", type="primary"):
            if uploaded is None:
                st.error("Please upload a results image or PDF.")
                return
            if not key:
                st.error(
                    "Provide a Gemini API key in the sidebar or set GOOGLE_API_KEY."
                )
                return
            st.session_state.pop("transcription", None)
            st.session_state.revision = st.session_state.get("revision", 0) + 1
            with st.spinner("Transcribing the statement…"):
                st.session_state.transcription = extract_document(
                    source, api_key=key, model=model, prompt=prompt
                )
        raw = st.session_state.get("transcription")
    if raw is not None:
        show_report(build_report(review(raw)), decimals)


if __name__ == "__main__":
    try:
        main()
    except (ExtractionError, StatementError) as error:
        st.error(str(error))
