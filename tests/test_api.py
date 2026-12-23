import asyncio
from io import BytesIO

import httpx
from openpyxl import load_workbook

from result_beautifier.api import app


def call(url, **kwargs):
    async def perform():
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app), base_url="http://test"
        ) as client:
            if not kwargs:
                return await client.get(url)
            return await client.post(url, **kwargs)

    return asyncio.run(perform())


def test_schema_and_review(raw):
    assert "columns" in call("/schema").json()["required"]
    result = call("/review", json=raw).json()
    assert result["exportable"]
    assert result["metrics"]["Net Profit"]["Q1FY26"] == 27
    assert result["metrics"]["Revenue"]["Q1FY26 YoY %Δ"] == 25
    sheet = load_workbook(BytesIO(call("/export", json=raw).content), read_only=True)
    assert sheet["Metrics QoQ YoY"]["B2"].value == 120


def test_failed_review(raw):
    raw["tax"][0] = "600"
    response = call("/review", json=raw).json()
    assert not response["exportable"] and response["metrics"] is None
    assert call("/export", json=raw).status_code == 422


def test_reject_invalid_inputs(statement):
    assert call("/review", content=b"{}").status_code == 415
    assert (
        call(
            "/review", content=b"{", headers={"Content-Type": "application/json"}
        ).status_code
        == 400
    )
    assert call("/review", json=statement).status_code == 422
    assert call("/review", json={"x": "A" * 300000}).status_code == 413
