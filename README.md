# Result Beautifier

Compare quarterly results from Indian companies and export the analysis to Excel. I built this to cut down the manual work of copying numbers from a filing and finding the right quarters to compare.

## Try the example

Use Python 3.12. From the project directory, run the following commands on macOS or Linux.

```bash
python3.12 -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements.txt
python -m streamlit run result_app.py
```

Turn on **Try sample results without an API key**. The [example](examples/source_table.json) contains synthetic consolidated results for a fictional manufacturer. It skips document extraction and runs the same checks, tables and export as an uploaded statement.

| Revenue (₹ crore) | Q1FY26 | Q4FY25 | Q1FY25 |
| --- | ---: | ---: | ---: |
| Amount | 120 | 100 | 96 |
| Change to Q1FY26 | — | +20% QoQ | +25% YoY |

Q1FY26 ended in June 2025. Its previous quarter was March 2025 and its year-ago quarter was June 2024. The app uses the fiscal labels to find each comparison. It skips Q4FY25's QoQ comparison because Q3FY25 is absent.

## Analyse a filing

1. Turn off sample mode. Supply a Gemini API key in the sidebar or set `GOOGLE_API_KEY` in the server environment. Choose a model available to your account or enter its name.
2. Upload one PDF, PNG or JPEG. The app looks for a consolidated quarterly income statement. Check the preview and enter a page number if the automatic choice is wrong or the document has no usable text layer.
3. Choose **Extract quarterly results**. Gemini receives the selected page as an image and the prompt. API charges may apply. Use only documents you can share with Google.
4. Check the dates, unit and basis under **Review or correct the source table**. An edit reruns the calculations locally. Use the original units and keep all source columns aligned.
5. The app enables Excel download only when the four totals match. The workbook includes the expense breakdown, metrics, reconciliation and footnotes.

## How a statement becomes a report

```mermaid
flowchart LR
  A[PDF or image] --> B[Local page selection and preview]
  B --> C[Gemini transcription]
  C --> D[Schema validation and review]
  D --> E[Decimal arithmetic]
  E --> F{Published totals match?}
  F -->|No| D
  F -->|Yes| G[Excel report]
```

The model copies rows in the printed unit, including cumulative columns. Python filters by period type before assigning fiscal years, so the same date can label a March quarter and a full year. Income, expenses, profit before tax and net profit must reconcile exactly. Expense totals include depreciation and finance costs. Operating expenses exclude both. Signed inventory, own-use adjustments, associates, joint ventures and exceptional items are applied once. Blank cells require review. Absent optional rows add nothing separately.

Growth compares against the exact preceding quarter or same quarter last year. A zero base yields no rate. Margins use unrounded ratios. The app shows relative changes for percentage rows.

## Evaluation on real filings

Gemini 3.5 Flash Lite read one consolidated page per filing. Reference values were transcribed independently before the original run. The test covers three quarterly columns per document. Scores count exact agreements after rounding to two decimals.

| Single-page checks | Original | Revised |
| --- | ---: | ---: |
| Source inputs | 59/90 | 90/90 |
| Profit before and after tax | 6/18 | 18/18 |
| Operating expenses, operating profit and margins | 3/36 | 36/36 |
| QoQ and YoY rates | 33/66 | 66/66 |

The revised full-document path selected the same pages and matched 210/210 checks. The original full-document path returned 33/140 matches on two files and failed on the third. A transient server error required one retry on the revised isolated Maruti page.

- [Britannia · page 1](https://media.britannia.co.in/Unaudited_Consolidated_Financial_Results_30_06_2025_39b4a39a66.pdf#page=1)
- [Asian Paints · page 11](https://www.asianpaints.com/content/dam/asianpaints/website/secondary-navigation/investors/announcements-pdfs/2025-2026/Outcome-of-Board-Meeting-in-accordance-with-the-SEBI-Listing-Obligations-and-Disclosure-Requirements-Regulations-2015-Financial-Results.pdf#page=11)
- [Maruti Suzuki · page 5](https://www.marutisuzuki.com/content/dam/arena-eds/corporate/pdf/company-reports/2026-2027/unaudited-financial-results-for-the-quarter-ended-30th-september-2026.pdf#page=5)

These examples informed development. They are a regression benchmark, and the two input modes share the same page images. A wrong unit or a consistently mislabelled quarter can pass every arithmetic check. Inspect the source. Financial institutions, multi-page tables and nonstandard line items may require a different schema.

## Development

```bash
python -m pip install -r requirements-dev.txt
python -m pytest -q
ruff check .
ruff format --check .
docker build -t result-beautifier .
docker run --rm -p 127.0.0.1:8501:8501 result-beautifier
```

The offline tests use synthetic data. The original normalised example remains available for backwards compatibility. Live extraction always requires raw dated columns.

## Local review API

To check a transcription independently of the UI, start the optional Starlette server on loopback. It never calls Gemini and accepts only the raw table schema.

```bash
python -m uvicorn result_beautifier.api:app --host 127.0.0.1 --port 8000
```

In another terminal, use the synthetic example.

```bash
curl http://127.0.0.1:8000/schema
curl --json @examples/source_table.json http://127.0.0.1:8000/review
curl --fail --json @examples/source_table.json http://127.0.0.1:8000/export -o results.xlsx
```

Review returns computed checks and hides metrics on a mismatch. Export returns HTTP 422 for mismatched totals. Limit requests to 256 KiB. Keep this unauthenticated demo local.
