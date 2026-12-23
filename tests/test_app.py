import json
from pathlib import Path
from unittest.mock import patch

from streamlit.testing.v1 import AppTest

APP = Path(__file__).parents[1] / "result_app.py"


def test_requires_upload_and_key_before_calling_gemini(monkeypatch, pdf_bytes):
    monkeypatch.delenv("GOOGLE_API_KEY", raising=False)
    with patch("result_beautifier.extraction.genai.Client") as client:
        app = AppTest.from_file(str(APP)).run()
        app.button[0].click().run()
        assert "upload" in app.error[0].value
        app.file_uploader[0].upload("results.pdf", pdf_bytes, "application/pdf").run()
        app.button[0].click().run()
        assert "API key" in app.error[0].value
        client.assert_not_called()


def test_pdf_to_excel_without_network(raw, pdf_bytes):
    with patch("result_beautifier.extraction.genai.Client") as client:
        generate = client.return_value.__enter__.return_value.models.generate_content
        generate.return_value.text = json.dumps(raw)
        app = AppTest.from_file(str(APP)).run()
        app.sidebar.text_input[0].set_value("test")
        app.file_uploader[0].upload("results.pdf", pdf_bytes, "application/pdf").run()
        app.button[0].click().run()
        assert not app.exception
        assert not app.error
        generate.assert_called_once()
        assert len(app.dataframe) == 4
        assert len(app.get("download_button")) == 1


def test_invalid_response_has_no_download(monkeypatch, pdf_bytes):
    monkeypatch.setenv("GOOGLE_API_KEY", "test")
    with patch("result_beautifier.extraction.genai.Client") as client:
        generate = client.return_value.__enter__.return_value.models.generate_content
        generate.return_value.text = '{"unit": "₹ Crores", "periods": ["FY25"]}'
        app = AppTest.from_file(str(APP)).run()
        assert app.sidebar.text_input[0].value == ""
        app.file_uploader[0].upload("results.pdf", pdf_bytes, "application/pdf").run()
        app.button[0].click().run()
        assert not app.exception
        assert "dated table" in app.error[0].value
        assert not app.get("download_button")


def test_sample_runs_without_a_key_or_an_upload(monkeypatch, pdf_bytes):
    monkeypatch.delenv("GOOGLE_API_KEY", raising=False)
    with patch("result_beautifier.extraction.genai.Client") as client:
        app = AppTest.from_file(str(APP)).run()
        app.toggle[0].set_value(True).run()
        assert not app.exception
        assert not app.error
        metrics = app.dataframe[2].value
        assert metrics.loc["Revenue", "Q1FY26 QoQ %Δ"] == "20.00"
        assert metrics.loc["Revenue", "Q1FY26 YoY %Δ"] == "25.00"
        assert len(app.get("download_button")) == 1
        app.toggle[0].set_value(False).run()
        assert not app.dataframe
        client.assert_not_called()


def test_precision_change_reuses_result_and_new_upload_clears_it(
    raw, monkeypatch, pdf_bytes
):
    monkeypatch.setenv("GOOGLE_API_KEY", "test")
    with patch("result_beautifier.extraction.genai.Client") as client:
        generate = client.return_value.__enter__.return_value.models.generate_content
        generate.return_value.text = json.dumps(raw)
        app = AppTest.from_file(str(APP)).run()
        app.file_uploader[0].upload("first.pdf", pdf_bytes, "application/pdf").run()
        app.button[0].click().run()
        app.sidebar.number_input[0].set_value(3).run()
        assert app.dataframe[2].value.loc["Revenue", "Q1FY26"] == "120.000"
        app.file_uploader[0].upload(
            "second.pdf", pdf_bytes + b"\n", "application/pdf"
        ).run()
        assert not app.exception
        assert not app.dataframe
        assert not app.get("download_button")
        generate.assert_called_once()


def test_discrepancy_has_no_download(raw, pdf_bytes, monkeypatch):
    monkeypatch.setenv("GOOGLE_API_KEY", "test")
    raw["pat"][0] = "30.00"
    with patch("result_beautifier.extraction.genai.Client") as client:
        client.return_value.__enter__.return_value.models.generate_content.return_value.text = json.dumps(
            raw
        )
        app = AppTest.from_file(str(APP)).run()
        app.file_uploader[0].upload("results.pdf", pdf_bytes, "application/pdf").run()
        app.button[0].click().run()
        assert not app.exception
        assert "Export paused" in app.error[0].value
        assert not app.get("download_button")
