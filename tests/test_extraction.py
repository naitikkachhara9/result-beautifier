import base64
import json
from unittest.mock import patch

import httpx
import pytest
from google.genai import errors

from result_beautifier.extraction import (
    ExtractionError,
    extract_statement,
    parse_response,
)
from result_beautifier.prompts import JSON_INSTRUCTIONS


def test_accepts_fenced_json():
    assert parse_response('```json\n{"periods": ["Q1FY26"]}\n```') == {
        "periods": ["Q1FY26"]
    }


@pytest.mark.parametrize("response", [None, "", "[]", "invalid", "{}{}"])
def test_rejects_missing_or_ambiguous_response(response):
    with pytest.raises(ExtractionError):
        parse_response(response)


@pytest.mark.parametrize(
    ("data", "mime"), [(b"", "application/pdf"), (b"abc", "text/plain")]
)
def test_rejects_invalid_upload_before_creating_client(data, mime):
    with patch("result_beautifier.extraction.genai.Client") as client:
        with pytest.raises(ExtractionError):
            extract_statement(data, mime, api_key="test", model="example")
        client.assert_not_called()


@pytest.mark.parametrize(
    "mime", ["application/pdf", "image/jpeg", "image/png", "image/jpg"]
)
def test_sends_selected_page_or_original_image(mime, pdf_bytes, raw):
    with patch("result_beautifier.extraction.genai.Client") as client:
        generate = client.return_value.__enter__.return_value.models.generate_content
        generate.return_value.text = json.dumps(raw)
        result = extract_statement(
            pdf_bytes if mime == "application/pdf" else b"example",
            mime,
            api_key="test",
            model="custom",
            prompt="Read",
        )
        client.assert_called_once_with(api_key="test")
        assert result["columns"] == raw["columns"]
        args = generate.call_args.kwargs
        instructions, document = args["contents"]
        assert instructions.startswith("Read")
        assert JSON_INSTRUCTIONS.strip() in instructions
        assert args["config"].response_json_schema["properties"]["pat"]
        if mime == "application/pdf":
            assert document.inline_data.data.startswith(b"\x89PNG")
            assert document.inline_data.mime_type == "image/png"
        else:
            assert document.inline_data.data == b"example"
            assert document.inline_data.mime_type == mime.replace(
                "image/jpg", "image/jpeg"
            )
        assert args["model"] == "custom"
        assert args["config"].response_mime_type == "application/json"


@pytest.mark.parametrize(
    "error", [errors.APIError(403, {"message": "secret"}), httpx.ConnectError("secret")]
)
def test_does_not_display_provider_error_details(error):
    with (
        patch("result_beautifier.extraction.genai.Client", side_effect=error),
        pytest.raises(ExtractionError) as exc,
    ):
        extract_statement(b"example", "image/png", api_key="secret", model="example")
    assert "secret" not in str(exc.value)


def test_real_sdk_serializes_and_parses_a_statement_without_network(raw, pdf_bytes):
    """Exercise the SDK itself, replacing only its outbound HTTP transport."""
    response = {
        "candidates": [
            {
                "content": {
                    "role": "model",
                    "parts": [{"text": json.dumps(raw)}],
                },
                "finishReason": "STOP",
            }
        ]
    }

    def respond(client, request, **kwargs):
        body = json.loads(request.content)
        assert request.url.path.endswith("/models/example:generateContent")
        assert body["generationConfig"]["responseMimeType"] == "application/json"
        attachment = body["contents"][0]["parts"][1]["inlineData"]
        assert base64.b64decode(attachment["data"]).startswith(b"\x89PNG")
        return httpx.Response(200, request=request, json=response)

    with patch.object(httpx.Client, "send", respond):
        result = extract_statement(
            pdf_bytes, "application/pdf", api_key="test", model="example"
        )
    assert result["revenue"] == raw["revenue"]
