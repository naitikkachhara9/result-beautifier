import json
from pathlib import Path

import pytest


@pytest.fixture
def statement():
    path = Path(__file__).parents[1] / "examples" / "quarterly_results.json"
    return json.loads(path.read_text(encoding="utf-8"))


@pytest.fixture
def raw():
    return json.loads(
        (Path(__file__).parents[1] / "examples" / "source_table.json").read_text()
    )


@pytest.fixture
def pdf_bytes():
    from io import BytesIO

    import pypdfium2 as pdf

    stream = BytesIO()
    with pdf.PdfDocument.new() as doc:
        doc.new_page(200, 300).close()
        doc.save(stream)
    return stream.getvalue()
