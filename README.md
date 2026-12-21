# GridSentry : Cascading Infrastructure Failure & Intelligent Crew Dispatcher

**Live site: https://samarium-roan.vercel.app**

GridSentry simulates how one infrastructure failure cascades through the power, water and communications network of a fictional port city, predicts what fails next and when, and ranks which repair crew to send first. All data is fictional. The predictions come from a simple rule-based model and are **not** real-world engineering predictions.

> The site is hosted on Vercel and talks to a separate backend. If the backend has been idle it may take up to a minute to wake up, so the first load can show "Could not load the simulation". Wait a moment and reload.

## What it does
- **Dependency graph** of 12 facilities (substations, pumps, telecom, hospital, emergency centre) with live status colours.
- **Failure simulation**: fail any node, scrub a 12 hour timeline, and see which dependents fail, when, and with what risk score.
- **Restore and reset**: repair a failure, extend a backup supply, or reset to a clean city or a preset scenario.
- **Crew dispatcher**: ranks repair targets with an explainable priority score, matches crews by skill, travel time and availability, and lets you assign or reassign crews.
- **AI assistant** (Amazon Bedrock, optional): incident explanations, crew briefings and an "Ask GridSentry" chat. The AI only explains what the engine computed. It never changes predictions or crew rankings, and a deterministic fallback is used when Bedrock is unavailable.
- **Incident history** that survives resets, and a separate simulation per visitor in the deployed site.

## Tech stack
| Part | Technology |
|---|---|
| Frontend | React 19, TypeScript, Vite 7, Tailwind CSS v4, React Flow, Recharts |
| Backend | Python 3.13, FastAPI, Pydantic v2, NetworkX, Uvicorn |
| Storage | Local JSON files (default) or Amazon DynamoDB |
| AI | Amazon Bedrock (Nova 2 Lite) with a built-in fallback |
| Hosting options | Vercel + Render (no AWS needed), or AWS: Amplify, Lambda, API Gateway, DynamoDB, CloudWatch |

## Deployment
| Piece | Where | Notes |
|---|---|---|
| Website | Vercel: https://samarium-roan.vercel.app | root `frontend`, build `npm run build:production`, output `dist` |
| Backend API | Render (Docker, root `backend`) | health check `/health` |

Environment variables:

| Where | Variable | Value |
|---|---|---|
| Vercel | `VITE_API_BASE_URL` | the backend URL, `https`, no trailing slash |
| Vercel | `VITE_POLL_MS` | optional, for example `5000` |
| Render | `SAMARIUM_ENV` | `production` |
| Render | `SAMARIUM_STORAGE` | `local` (or `dynamodb` on AWS) |
| Render | `SAMARIUM_CORS_ORIGINS` | `https://samarium-roan.vercel.app` (exact, no trailing slash) |
| Render | `BEDROCK_MODEL_ID` | leave unset to use the built-in fallback AI |

No secrets belong in the frontend. Every `VITE_*` value is public. After deploying, check the API with `python3 scripts/verify_deployment.py <backend-url> --origin https://samarium-roan.vercel.app`. The full variable list and the AWS route are in [docs/PRODUCTION.md](docs/PRODUCTION.md) and [docs/DEPLOYMENT.md](docs/DEPLOYMENT.md).

## Run it
You need two terminals.

**Terminal 1: backend** (Python 3.11+)
```bash
cd backend
python -m venv .venv
source .venv/bin/activate          # Windows PowerShell: .venv\Scripts\Activate.ps1
pip install -r requirements-dev.txt
uvicorn app.main:app --reload      # http://localhost:8000/docs
```

**Terminal 2: frontend** (Node 20.19+ or 22.12+)
```bash
cd frontend
npm ci
npm run dev                        # http://localhost:5173
```

The dev server proxies `/api` to `http://127.0.0.1:8000`.

Run the tests with `pytest -v` from `backend/`.

## Try a cascade
1. Open **Infrastructure Network** and click **Clear all failures**, then **Manual dispatch**.
2. Click **Substation A**, then **Simulate Failure**.
3. Drag the timeline to **T+01:30**: Water Pump 4 fails as its 90 min backup runs out.
4. Drag back to **T+01:00**, open Water Pump 4 and click **Restore backup (+2 h)**: its failure moves to T+03:30.

## Try the dispatcher
1. Click **Clear all failures**, then **Manual dispatch**, and fail **Substation A** at T+00:00.
2. Open **Crew Dispatcher**. Crew Alpha is suggested, and the Emergency Response Center will be saved.
3. Click **Assign**.
4. Select **Crew Delta** and click **Reassign**. Delta is slower at electrical work, so the
   Emergency Response Center now goes down at T+02:45.

## API

Time is simulated: `at` is minutes since T=0 (0-720). `mode` is `none` or `dispatch`.

| Method | Endpoint | Input |
|---|---|---|
| POST | `/api/simulate/failure` | `{"node_id": "sub_a", "at": 0}` |
| POST | `/api/simulate/restore` | Repair a failure: `{"node_id": "sub_a", "at": 60}`. Restore backup: `{"node_id": "pump_4", "at": 60, "backup_minutes": 150}` |
| GET | `/api/infrastructure` | |
| GET | `/api/incidents` | `?at=60&mode=none` |
| GET | `/api/simulation/state` | `?at=60&mode=none` |
| POST | `/api/simulation/reset` | Empty, or `{"scenario_id": "dual-pump"}` |
| GET | `/api/simulation/forecast` | Time series for the dashboard charts |

`backup_minutes` is how long the restored supply lasts, counted from `at`.

### Dispatcher

| Method | Endpoint | Input |
|---|---|---|
| GET | `/api/dispatcher/assignments` | `?at=0&mode=dispatch` |
| POST | `/api/dispatcher/assign` | `{"node_id": "sub_a", "crew_id": "crew_alpha", "at": 0}` |
| POST | `/api/dispatcher/reassign` | Same body. Replaces the target's crew, or moves a busy crew |
| POST | `/api/dispatcher/recalculate` | `{"at": 0}`, optionally with `weights` and/or `crew_availability` |

`mode=none` is manual dispatch (crews are suggested, and only operator assignments run).
`mode=dispatch` also assigns free crews automatically.

## How the engine works

**Propagation** (`backend/app/engine/propagation.py`)
- A node's incoming edges are grouped by dependency type, or by `redundancy_group`.
- A group is lost when `sum(strength of failed providers) / providers >= failure_threshold` (default 0.75).
- The node then fails at `time lost + backup duration`.
- Nodes are processed once each, in order of failure time, so cycles terminate.

**Risk score** (`backend/app/engine/risk.py`)

| Factor | Weight |
|---|---|
| Dependency strength lost (exposure) | 35% |
| Node criticality / 10 | 25% |
| Urgency: `1 - minutes remaining / 240` | 25% |
| Failing direct providers / 3 (capped at 1) | 15% |

Failed nodes score 100. Nodes protected by redundancy are multiplied by 0.6.
0-24 Low, 25-49 Moderate, 50-74 High, 75-100 Critical.

**Repair priority** (`backend/app/engine/prioritization.py`)

`priority = 100 * sum(weight * factor) / sum(weights)`, each factor between 0 and 1.

| Factor | Default weight |
|---|---|
| Criticality of the most important node at stake, scaled by type (hospitals and emergency services highest) | 30% |
| Time before the next predicted failure | 20% |
| Downstream nodes protected | 15% |
| Lack of alternative infrastructure | 15% |
| Repair duration (shorter scores higher) | 10% |
| Crew travel time and specialization | 10% |

Weights can be changed from the Crew Dispatcher page or `POST /api/dispatcher/recalculate`.
The score decides the order. Each target then gets the free qualified crew that can finish soonest.
Assignment replay is in `backend/app/engine/dispatch.py`.

## Model assumptions
- Backup durations are fixed. No partial capacity or load shifting.
- The weights and thresholds are chosen by hand, not calibrated against real data.
- Dependents recover immediately once their root failure is repaired.
- Risk scores assume no future action, other than crew repairs that have already finished.
- Crews are assigned greedily in priority order, which is not guaranteed to be globally optimal.
- Reassigning a crew discards its progress on the job. Travel time uses straight-line distance.

## Layout
```
backend/app/engine/     propagation, risk, prioritization, dispatch (pure Python, no HTTP)
backend/app/services/   orchestration
backend/app/api/        REST routes only
backend/app/data/       seed city + storage interfaces
frontend/src/           React dashboard; src/data/source.ts is the API client
```

## Status
- [x] Backend, cascading failure engine, risk scoring, REST API, tests
- [x] React dashboard + React Flow dependency graph, connected to the API
- [x] Intelligent crew dispatcher with explainable prioritization
- [x] Bedrock incident explanations, crew briefings and Ask GridSentry chat
- [x] DynamoDB repository, Lambda handler, SAM template, Amplify config, CloudWatch (tested locally against DynamoDB emulators, not yet deployed to a real AWS account)
- [x] Website deployed on Vercel; backend on Render


## AI features (Amazon Bedrock)

The app works with no AWS account. Without Bedrock, the same UI shows deterministic summaries built from the engine output, labelled as such.

### Turn Bedrock on
1. Use an IAM user or role that is allowed `bedrock:InvokeModel` for your model and its inference profile.
2. `cd backend && pip install -r requirements-dev.txt`
3. `cp .env.example .env` and fill in the two credential values. If you use `aws configure` or an IAM role, delete those two lines instead.
4. `uvicorn app.main:app --reload --env-file .env`
5. Check `http://127.0.0.1:8000/api/ai/status` shows `"configured": true`, then simulate a failure. The analysis panel should say "Written by Amazon Bedrock". If it does not, the panel shows the reason and the backend log has the full error.

`configured` only means a model ID is set; the first AI request is what tests the credentials.

The default is Amazon Nova 2 Lite through the global inference profile (requests can be processed outside India). Any model that supports the Converse API can be set in `BEDROCK_MODEL_ID`.

### Endpoints
| Method | Path | Body |
|---|---|---|
| GET | `/api/ai/status` | |
| POST | `/api/ai/incident` | `{node_id, at, mode}` |
| POST | `/api/ai/briefing` | `{node_id, at, mode}` |
| POST | `/api/ai/chat` | `{question, history, at, mode}` |

### How it is kept honest
- `backend/app/ai/` only reads from the engine and dispatcher. It has no write path to failures, rankings or assignments, and the model is given no tools.
- The model receives structured JSON: node states, predicted times, risk scores, repair ranking, crews. "What if X fails?" is computed by the real propagation engine first and passed in as data.
- Responses containing a `T+HH:MM` time or a duration that is not in that JSON are discarded and replaced by the fallback. A briefing that names the wrong crew is also discarded. These are targeted checks and cannot catch every possible wrong sentence.
- AWS errors are logged on the backend and reduced to a safe message before reaching the browser.
- The analysis runs automatically after a change to the simulation. Moving the timeline marks it out of date and waits for you to press Update, so scrubbing does not spend Bedrock calls.


## One source of truth

Failures, restores, crew assignments, weights and the incident log are saved by the backend as one record. Every panel is derived from it:

```
React (state.tsx)  ->  FastAPI  ->  SimulationRecord (JSON file, one revision counter)
 graph, metrics, incidents, alerts, crew ranking, history, AI context
```

- Every response carries the record's `revision`. The browser loads state and dispatch together and refetches if their revisions differ, so two panels can never show different moments.
- The browser polls `GET /api/simulation/revision` every 2.5 s. A change made elsewhere (another tab, `curl`) appears on its own; a backend outage shows a banner, keeps the last known state on screen, and recovers by itself.
- There is no mock data in the frontend. Incident History comes from `GET /api/incidents/history`, which keeps earlier runs after a reset (marked "Cleared by reset").
- Notifications (toasts and the bell) are derived from changes between backend frames. Dismissing them is a view setting kept in the browser.

| Method | Path | Purpose |
|---|---|---|
| GET | `/api/simulation/revision` | Change counter for polling |
| GET | `/api/incidents/history` | Incident log, newest first, across runs |

Errors the UI handles: backend unreachable, unknown node/crew/scenario (404), duplicate or impossible actions (409), invalid input (422), missing or refused AWS credentials (falls back to built-in summaries).


## Production

See [docs/PRODUCTION.md](docs/PRODUCTION.md) for the build instructions, environment variables, required secrets (none are needed by the app) and the remaining deployment blockers, and [docs/DEPLOYMENT.md](docs/DEPLOYMENT.md) for the AWS steps.

## Per-visitor simulations

Deployed builds give each browser its own simulation (a random session id in localStorage, sent as `?session=`), so visitors do not see or reset each other's failures. `npm run dev` and plain API calls use one shared simulation. See `docs/DEPLOYMENT.md` and `frontend/.env.example` (`VITE_STATE_SCOPE`).

## Running on AWS

GridSentry runs unchanged on AWS: Amplify (React), API Gateway + Lambda (FastAPI), DynamoDB (six tables), Bedrock, CloudWatch. Locally it still needs no AWS account.

- **Deployment guide, data model, IAM, monitoring, troubleshooting:** [`docs/DEPLOYMENT.md`](docs/DEPLOYMENT.md)
- Infrastructure: [`template.yaml`](template.yaml) (AWS SAM), [`amplify.yml`](amplify.yml)
- Environment templates: [`backend/.env.example`](backend/.env.example), [`frontend/.env.example`](frontend/.env.example), [`samconfig.example.toml`](samconfig.example.toml)
- Storage is chosen by `SAMARIUM_STORAGE=local|dynamodb`. Business logic only sees the repository interface in `backend/app/data/repository.py`; `JsonStateRepository` and `DynamoStateRepository` both implement it, and tests prove the API behaves identically on both.
- Extra endpoints backed by the saved history: `GET /api/audit/versions`, `/api/audit/incidents?node_id=&run=`, `/api/audit/assignments?crew_id=&run=`.


## Control-room interface

- **Dashboard indicators** (Overview): city health score (engine `health_pct`), total cascading risk (criticality-weighted share of the network failed or predicted to fail), critical facilities affected (criticality 8 or more), time to next failure, repairs in progress (crews on site), recovery % (affected nodes back to normal). Hover a card for its definition.
- **Cascading failure timeline**: `GET /api/simulation/timeline?mode=` returns every moment of the cascade (supply lost, risk level, predicted failure, crew dispatched/arrived, repair complete, recovery) with minutes computed by the engine (`backend/app/engine/timeline.py`). The UI only formats them; clicking a row moves the clock there. Rows after the clock are marked predicted.
- **Graph**: nodes fade to red with a one-time flash when they fail; selecting or hovering a node highlights what depends on it (and keeps its causes visible) while dimming unrelated nodes; edges on a cascade path animate; only critical nodes pulse.
- **Motion**: every animation is switched off by the OS "reduce motion" setting or Settings, Reduce motion.
