"""Small local HTTP interface for reviewing and exporting existing transcriptions."""

import json

from starlette.applications import Starlette
from starlette.concurrency import run_in_threadpool
from starlette.requests import Request
from starlette.responses import JSONResponse, Response
from starlette.routing import Route

from .excel import export_excel
from .financials import StatementError
from .prompts import SCHEMA
from .report import calculate_report
from .statement import read_statement

MAX_BYTES = 256 * 1024


def process(payload, download):
    if not isinstance(payload, dict):
        raise StatementError("Expected a transcribed statement object.")
    # Provenance is application metadata, never trust a client's claim about a PDF.
    payload.pop("_source", None)
    report = calculate_report(read_statement(payload))
    report.footnotes[0] = report.footnotes[0].replace(
        "Uploaded image", "Submitted JSON"
    )
    if download:
        content = export_excel(report)
        return Response(
            content,
            media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
            headers={
                "Content-Disposition": 'attachment; filename="results.xlsx"',
                "Cache-Control": "no-store",
            },
        )
    return JSONResponse(
        {
            "exportable": not report.issues,
            "issues": report.issues,
            "unit": report.unit,
            "notes": report.footnotes,
            "checks": json.loads(
                report.checks.to_json(orient="index", double_precision=14)
            ),
            "metrics": None
            if report.issues
            else json.loads(
                report.metrics.to_json(orient="index", double_precision=14)
            ),
        },
        headers={"Cache-Control": "no-store"},
    )


async def evaluate(request: Request):
    if (
        request.headers.get("content-type", "").split(";")[0].lower().strip()
        != "application/json"
    ):
        return JSONResponse({"error": "Send application/json."}, 415)
    raw = bytearray()
    async for chunk in request.stream():
        if len(raw) + len(chunk) > MAX_BYTES:
            return JSONResponse({"error": "Statement exceeds 256 KiB."}, 413)
        raw.extend(chunk)
    try:
        return await run_in_threadpool(
            process, json.loads(raw), request.url.path == "/export"
        )
    except StatementError as exc:
        return JSONResponse({"error": str(exc)}, 422)
    except (ValueError, RecursionError):
        return JSONResponse({"error": "Invalid JSON."}, 400)


async def schema(request):
    return JSONResponse(SCHEMA)


app = Starlette(
    routes=[
        Route("/schema", schema),
        Route("/review", evaluate, methods=["POST"]),
        Route("/export", evaluate, methods=["POST"]),
    ]
)
