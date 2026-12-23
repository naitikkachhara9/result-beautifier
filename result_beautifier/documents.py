"""Locate the quarterly income statement locally. Never trust embedded OCR for figures."""

import re
import threading
from contextlib import closing
from dataclasses import dataclass
from io import BytesIO

import pypdfium2 as pdf

from .financials import StatementError

# PDFium is not thread-safe. Streamlit can run sessions on different threads.
_PDF_LOCK = threading.Lock()


@dataclass(frozen=True)
class Document:
    data: bytes
    mime_type: str
    page: int | None = None
    page_count: int = 1
    consolidated: bool = False


def page_score(text: str) -> tuple[int, bool]:
    """Prefer a dense P&L table to cover letters, balance sheets and press releases."""
    text = " ".join(text.lower().split())
    heading = text[:480]
    digits = sum(ch.isdigit() for ch in text)
    consolidated = bool(re.search(r"\bconsol[i1l]d", heading))
    if digits < 80 or re.search(
        r"cash flows?|assets and liabilities|balance sheet", heading[:240]
    ):
        return 0, False
    # Tolerate common OCR variations in headings, including 'quartcr'.
    quarter = bool(re.search(r"[qo]uart|three months|3 months", heading))
    income = sum(
        bool(re.search(pattern, text))
        for pattern in (
            "revenue",
            "expens",
            "profit before",
            "depreciation",
            "tax expense",
        )
    )
    if not quarter or (income < 2 and digits < 350):
        return 0, False
    score = min(digits, 900) + 55 * income + 1200 * consolidated
    if "press release" in heading or heading.startswith("notes"):
        score -= 900
    return score, consolidated


def _select(doc, requested):
    if requested is not None or len(doc) == 1:
        page = requested if requested is not None else 1
        if not 1 <= page <= len(doc):
            raise StatementError(f"Choose a page between 1 and {len(doc)}.")
        with (
            closing(doc[page - 1]) as selected,
            closing(selected.get_textpage()) as text,
        ):
            _, consolidated = page_score(text.get_text_bounded())
        return page, consolidated
    best = (0, False, 0)
    for i in range(len(doc)):
        with closing(doc[i]) as page, closing(page.get_textpage()) as layer:
            score, consolidated = page_score(layer.get_text_bounded())
        if score > best[0]:
            best = (score, consolidated, i + 1)
    if not best[2]:
        raise StatementError(
            "Could not identify the results table. Enter its PDF page number."
        )
    return best[2], best[1]


def prepare_document(
    data: bytes, mime_type: str, page_number: int | None = None
) -> Document:
    if not data or mime_type != "application/pdf":
        return Document(data, mime_type)
    try:
        with _PDF_LOCK, pdf.PdfDocument(data) as doc:
            chosen, consolidated = _select(doc, page_number)
            with closing(doc[chosen - 1]) as page:
                # Render the actual printed pixels without any hidden PDF text layer.
                scale = 3000 / max(page.get_size())
                with closing(page.render(scale=scale)) as bitmap:
                    buffer = BytesIO()
                    bitmap.to_pil().save(buffer, format="PNG")
            return Document(
                buffer.getvalue(), "image/png", chosen, len(doc), consolidated
            )
    except (pdf.PdfiumError, ValueError, ZeroDivisionError) as exc:
        if isinstance(exc, StatementError):
            raise
        raise StatementError(
            "Cannot read this PDF. Upload an unlocked PDF or a clear image."
        ) from None
