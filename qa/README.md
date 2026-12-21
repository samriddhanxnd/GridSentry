# GridSentry QA harness

Black-box tests that drive the *running* application. They are separate from the unit tests in `backend/tests`.

| Script | What it drives | Port(s) |
|---|---|---|
| `qa_api.py` | live HTTP API vs an independent oracle (`oracle.py`): scenarios 1-4, adversarial input, restarts | 8100 |
| `qa_fuzz.py N` | N random fail / restore / resupply sequences vs the oracle plus invariants | 8101 |
| `qa_ai.py` | AI layer with a mock Bedrock Converse server: fallback, rejected output, every error class | 8200-8202, 9199 |
| `ui_qa.js` | real browser: navigation, graph, KPIs, timeline, search, filters, node actions | 8000, 4173 |
| `ui_qa2.js` | crews, scenarios, history, settings, notifications | 8000, 4173 |
| `ui_qa3.js` | later-time failure, multiple failures, AI panel + chat, backend outage, duplicate clicks, keyboard | 8000, 4173 |
| `ui_qa4.js` | phone (375, 320) and tablet (768): overflow, touch targets, details sheet fit | 8000, 4173 |

Set `PYTHON` to an interpreter that has the backend requirements (default `python3`). Run: build the frontend in shared-state mode (`VITE_STATE_SCOPE=shared npm run build`; the UI scripts also read and write the API directly, so the browser must use the same simulation as they do), then e.g. `/path/to/venv/bin/python qa/qa_api.py` or `node qa/ui_qa.js`.
The UI scripts start their own backend and `vite preview`; stop stray ones first:
`pkill -f "uvicorn app.main"; pkill -f "vite.js preview"`.

Regression coverage for bugs fixed in the QA pass: Escape in chat (`ui_qa3`), playback pacing (`ui_qa2`), tablet fit and touch
targets (`ui_qa4`), duplicate-click lock (`ui_qa3`), name/time pairing in AI output (`backend/tests/test_ai.py`).

The oracle was written from the documented rules by the same author as the engine; it is independent code, not an independent specification.

`ui_isolation.js` runs against the normal per-visitor build instead (`npm run build`): two browser contexts must not affect each other.

`ui_production.js` (needs `PYTHON` with only `backend/requirements.txt` and `requirements-server.txt`) builds the site for a separate API origin and runs the API with `python -m app.serve` in production mode: refresh and deep links, a redeploy while a tab is open, first-load failures, security headers, and a scan of the published files for secrets. `audit_crawl.js` crawls every page at three sizes with axe-core (`npm i axe-core` somewhere and set `AXE` to its `axe.min.js`).

`lambda_rehearsal.py` (run as `PYTHONPATH=backend /path/to/venv/bin/python qa/lambda_rehearsal.py`) invokes the real `app.lambda_handler.handler` with API Gateway HTTP API v2 events, production environment names, moto as a DynamoDB stand-in (real tables, real seed) and a mock Bedrock Converse server. It runs `scripts/verify_deployment.py` three times (Bedrock answering; Bedrock denied, API must stay correct and fall back; Bedrock denied with `--require-bedrock`, which must fail) and then checks invocation status codes, per-session DynamoDB partitions, TTL, seeded row counts and that logs hold no errors or credentials. It uses no AWS account and says nothing about IAM, Bedrock model access or API Gateway behaviour.
