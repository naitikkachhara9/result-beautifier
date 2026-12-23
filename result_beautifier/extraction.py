"""Gemini is only involved in reading the statement, never in exporting it."""

import json
import re

import httpx
from google import genai
from google.genai import errors, types

from .documents import Document, prepare_document
from .prompts import JSON_INSTRUCTIONS, MASTER_PROMPT, SCHEMA


class ExtractionError(Exception):
    """A message suitable for display without exposing API keys or document text."""


def parse_response(text: str | None) -> dict:
    content = (text or "").strip()
    fenced = re.fullmatch(
        r"```(?:json)?\s*(.*?)\s*```", content, re.DOTALL | re.IGNORECASE
    )
    if fenced:
        content = fenced.group(1)
    try:
        payload = json.loads(content)
    except json.JSONDecodeError:
        raise ExtractionError(
            "Gemini did not return valid JSON. Try a clearer statement."
        ) from None
    if not isinstance(payload, dict):
        raise ExtractionError("Expected a single JSON object for the statement.")
    return payload


def extract_statement(
    data: bytes,
    mime_type: str,
    *,
    api_key: str,
    model: str,
    prompt: str = MASTER_PROMPT,
    page_number: int | None = None,
) -> dict:
    source = prepare_document(data, mime_type, page_number)
    return extract_document(source, api_key=api_key, model=model, prompt=prompt)


def extract_document(
    source: Document, *, api_key: str, model: str, prompt: str = MASTER_PROMPT
) -> dict:
    """Submit the same page that the user previewed."""
    data, mime_type = source.data, source.mime_type
    if not data:
        raise ExtractionError("The uploaded file is empty.")
    if mime_type == "image/jpg":
        mime_type = "image/jpeg"
    if mime_type not in {"image/jpeg", "image/png", "application/pdf"}:
        raise ExtractionError("Upload a PDF, PNG or JPEG file.")
    instructions = prompt.strip() + "\n\n" + JSON_INSTRUCTIONS.strip()
    document = types.Part.from_bytes(data=data, mime_type=mime_type)
    try:
        # A separate client per request keeps credentials isolated across sessions.
        with genai.Client(api_key=api_key) as client:
            response = client.models.generate_content(
                model=model,
                contents=[instructions, document],
                config=types.GenerateContentConfig(
                    response_mime_type="application/json",
                    response_json_schema=SCHEMA,
                    temperature=0,
                ),
            )
    except errors.APIError as error:
        if error.code in (500, 502, 503, 504):
            raise ExtractionError(
                "Gemini is temporarily unavailable. Retry in a moment."
            ) from None
        if error.code == 429:
            raise ExtractionError(
                "Gemini quota exceeded. Check your quota or retry later."
            ) from None
        raise ExtractionError(
            "Gemini request failed. Check your API key and model access."
        ) from None
    except httpx.HTTPError:
        raise ExtractionError(
            "Could not reach Gemini. Check your connection and retry."
        ) from None
    payload = parse_response(response.text)
    if "columns" not in payload:
        raise ExtractionError(
            "Gemini returned no dated table. Check the selected page."
        )
    payload["_source"] = {
        "page": source.page,
        "page_count": source.page_count,
        "consolidated_heading": source.consolidated,
    }
    return payload
