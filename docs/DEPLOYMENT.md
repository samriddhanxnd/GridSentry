# Deploying GridSentry to AWS

GridSentry runs two ways from the same code: **locally with no AWS account** (the default), and on AWS using the architecture below. Switching is a configuration change (`SAMARIUM_STORAGE`), not a code change.

> **What has and has not been tested.** The DynamoDB code, the Lambda handler, the CloudFormation template (with `cfn-lint`) and the IAM policy were tested against an in-memory DynamoDB (moto) and a local DynamoDB server over HTTP, including the full browser test suite. It has **not** been deployed to a real AWS account by the author, and Bedrock has not been called for real. Expect to fix small things on the first real deploy (usually IAM permissions of the person deploying, or Bedrock model access). The troubleshooting table at the end lists the likely ones.

## Architecture

```
                 Browser
                    │ HTTPS
      ┌─────────────┴──────────────┐
      ▼                            ▼
 AWS Amplify Hosting         API Gateway (HTTP API)  ── access logs ─┐
 React app (static)          throttled, CORS by app                  │
 VITE_API_BASE_URL ────────►        │                                │
                                    ▼                                ▼
                         Lambda: FastAPI via Mangum            CloudWatch Logs
                         (graph engine + dispatcher)           alarms, dashboard
                           │                │
                           ▼                ▼
                       DynamoDB         Amazon Bedrock
                       6 tables         (Converse, via IAM role)
```

The browser never holds AWS credentials. Only the Lambda role can reach DynamoDB and Bedrock.

## Data model

One simulation = one `SimulationRecord` (failures, restores, assignments, weights). The graph and dispatcher logic are unchanged and only see a repository interface (`backend/app/data/repository.py`).

| Table | Partition key | Sort key | Index | Holds |
|---|---|---|---|---|
| `InfrastructureNodes` | `topology_id` | `node_id` | | Nodes and their properties. Row `#META` holds the city name and scenarios. |
| `InfrastructureDependencies` | `topology_id` | `edge_id` = `source#destination#type` | `by-destination` (`dest_key`, `source_key`) | Dependency edges |
| `RepairCrews` | `topology_id` | `crew_id` | | Crews, skills, repair multipliers |
| `SimulationHistory` | `simulation_id` | `rev` (number) | | One full snapshot per save. **The source of truth.** TTL attribute `expires_at`. |
| `Incidents` | `simulation_id#run` | `failed_at#node_id` | `by-node` | Incident log, one row per failure, kept across resets |
| `DispatchAssignments` | `simulation_id#run` | `at#kind#crew#node` | `by-crew` | Operator dispatch decisions (assignments, crew on/off duty) |

How each requirement is met:

- **Latest state, efficiently:** one strongly consistent `Query` on `SimulationHistory` with `ScanIndexForward=false, Limit=1`. The change counter the browser polls reads just the `rev` attribute.
- **History preserved:** every save appends a snapshot (`GET /api/audit/versions`). Set `HistoryTtlDays` to expire old ones.
- **No lost updates:** the new snapshot is written with `attribute_not_exists(rev)`. If two Lambda instances race, the loser gets HTTP 409 "changed by someone else" and nothing is overwritten.
- **Incidents and dispatch decisions** are projections of the snapshot, written right after it commits, so they can be queried by run, node or crew (`/api/audit/incidents`, `/api/audit/assignments`). If a projection write fails the state is still saved, the error is logged, and the next save repairs it.
- **Topology** is read once per Lambda container (cold start) and cached. After you change it, new containers pick it up; to force it immediately, update any function setting (for example bump an environment variable).
- One item is limited to 400 KB. The app refuses to save beyond ~380 KB with a clear message; a reset clears it.

## Prerequisites

- An AWS account and the AWS CLI v2, signed in (`aws configure sso` is preferable to long-lived keys). Never put keys in files in this repository.
- [AWS SAM CLI](https://docs.aws.amazon.com/serverless-application-model/latest/developerguide/install-sam-cli.html). Python 3.13 locally for `sam build`, or add `--use-container` (needs Docker).
- Node 20+ and Python 3.13 for the seed command.
- **Bedrock:** serverless models are enabled by default; the first call may need a payment method and, for some third-party models, Marketplace permissions. The default `global.amazon.nova-2-lite-v1:0` is a *global* inference profile, so requests can be processed outside your region. Leave `BedrockModelId` empty to run without AI (built-in summaries).
- Region: `ap-south-1` (Mumbai) is assumed in the examples.

## Quick path: one command

Why Lambda and not Render: the FastAPI app starts in about 0.4 s (measured locally, before AWS client setup), keeps no state in the process (every write goes to DynamoDB with optimistic concurrency), the largest response is about 11 KB against Lambda's 6 MB limit, and `app.lambda_handler.handler` (Mangum) wraps the unchanged app. No restructuring was needed, so Render is not required.

From your own machine, signed in to AWS (`aws configure sso`), with the AWS CLI and SAM CLI installed:

```bash
CORS_ORIGINS=http://localhost:5173 ./scripts/deploy.sh          # first deploy: placeholder origin
CORS_ORIGINS=https://main.d1abc.amplifyapp.com ./scripts/deploy.sh   # again, once Amplify gives you the real URL
```

`scripts/deploy.sh` shows the AWS identity and asks for confirmation, then runs `sam validate --lint`, `sam build`, `sam deploy`, seeds the topology, and finally runs `scripts/verify_deployment.py` against the live URL. Options (environment variables): `AWS_REGION` (default `ap-south-1`), `STACK_NAME`, `STAGE`, `BEDROCK_MODEL_ID` (`none` turns AI off), `ENABLE_DOCS` (`true` publishes `/docs`), `ALARM_EMAIL`, `ASSUME_YES=1`.

**Before the first deploy, enable model access in the Bedrock console** (Model access, for the model in `BEDROCK_MODEL_ID`, default `global.amazon.nova-2-lite-v1:0`). Without it the API still works and the AI panel uses the deterministic fallback; the script's Bedrock check will then fail, on purpose.

Stack outputs include `ApiUrl`, `HealthUrl` (`<ApiUrl>/health`) and `DocsUrl` (`<ApiUrl>/docs`, a 404 unless `EnableDocs=true`).

### Verify any deployment

```bash
python3 scripts/verify_deployment.py https://<api-id>.execute-api.<region>.amazonaws.com \
    --origin https://<your-site> --require-bedrock --expect-docs no
```

Standard library only. It uses a throwaway session, so it never touches a visitor's data. It checks `/health`, security headers, CORS (allowed, preflight, and a refused foreign origin), infrastructure retrieval, failure simulation, duplicate-failure refusal, incident history, dispatch recalculation, crew assignment (and refusal of an unqualified crew), the AI incident explanation (reports whether Bedrock or the fallback wrote it), restoration, reset, history surviving reset, 404/422/413 handling, and that errors leak no traces or ARNs. Exit code 0 means all passed, 1 a failure, 2 unreachable.

`qa/lambda_rehearsal.py` runs the real Lambda handler locally against a DynamoDB stand-in (moto) and a mock Bedrock. It is a rehearsal of the code path, not a substitute for the live check above.

## Steps (manual, equivalent to the script)

### 1. Deploy the backend

```bash
cp samconfig.example.toml samconfig.toml     # edit region/parameters; it is git-ignored
sam build                                     # add --use-container if you lack Python 3.13
sam deploy --guided                           # first time; afterwards just: sam deploy
```

`CorsOrigins` has no default and must be set. Your Amplify URL does not exist yet on the first deploy, so use `http://localhost:5173` as a placeholder now and replace it in step 4.5. Parameters you may want to change (all have defaults): `Stage`, `BedrockModelId`, `HistoryTtlDays`, `DeletionProtection`, `AlarmEmail`. Note the outputs: `ApiUrl`, `TablePrefix`, `SeederPolicyArn`, `DashboardUrl`.

### 2. Load the topology (once)

The API role is deliberately read-only on the topology tables, so loading is done by you, with your own credentials. Attach `SeederPolicyArn` to your IAM identity (or use an administrator for a first run).

```bash
cd backend
pip install -r requirements-dev.txt
export AWS_REGION=ap-south-1 SAMARIUM_STORAGE=dynamodb SAMARIUM_DDB_TABLE_PREFIX=gridsentry-prod-   # the TablePrefix output
python -m app.deploy.seed
```

Safe to repeat. It prints the row counts and removes rows no longer in `seed.json`.

### 3. Smoke test

```bash
curl https://<ApiUrl>/health                       # {"status":"ok","storage":"dynamodb"}
curl https://<ApiUrl>/api/infrastructure | head -c 300
```

A 503 here with a message about a missing table or topology means step 2 was skipped or the prefix is wrong.

### 4. Host the frontend with Amplify

Routing note: the site uses hash routes (`/#/map`), so the browser never asks the server for a nested path and a refresh cannot 404. No rewrite rule is required. As a safety net for any future switch to path routing, add this in Amplify under Hosting, Rewrites and redirects: source `</^[^.]+$|\.(?!(css|gif|ico|jpg|js|png|txt|svg|woff|woff2|ttf|map|json|webp)$)([^.]+$)/>`, target `/index.html`, type `200 (Rewrite)`.


1. Amplify console, **Create new app**, connect your Git repository.
2. The repository's `amplify.yml` is detected. Set the environment variable `AMPLIFY_MONOREPO_APP_ROOT=frontend`.
3. Add `VITE_API_BASE_URL` = the `ApiUrl` output (no trailing slash) and `VITE_POLL_MS` = `5000`.
4. Deploy. Copy the app's URL (for example `https://main.d1abc.amplifyapp.com`).
5. Allow that origin in the API: `sam deploy --parameter-overrides CorsOrigins=https://main.d1abc.amplifyapp.com` (keep your other overrides).

No Git? Run `VITE_API_BASE_URL=<ApiUrl> npm run build` in `frontend/`, zip the `dist` folder and use Amplify's manual deploy.

### 5. Verify

Open the Amplify URL, click a node, **Simulate Failure**. The header chip says **AI: Bedrock** when the model is configured. Open the CloudWatch dashboard (`DashboardUrl`) and see the request.

## Configuration reference

Backend (set by `template.yaml` in Lambda; `backend/.env.example` for local use):

| Variable | Default | Meaning |
|---|---|---|
| `SAMARIUM_STORAGE` | `local` | `local` (JSON file) or `dynamodb` |
| `SAMARIUM_STATE_PATH` | `.data/simulation.json` | Local state file |
| `SAMARIUM_DDB_TABLE_PREFIX` | `GridSentry-` | Prefix of the six table names |
| `SAMARIUM_TOPOLOGY_ID` | `port-meridian` | Which topology to load |
| `SAMARIUM_SIMULATION_ID` | `default` | Which saved simulation; use different ids for separate teams |
| `SAMARIUM_HISTORY_TTL_DAYS` | `0` | Expire snapshots after N days (0 = never) |
| `SAMARIUM_DDB_ENDPOINT` | empty | DynamoDB Local / moto URL |
| `SAMARIUM_CORS_ORIGINS` | `http://localhost:5173` | Allowed browser origins, comma-separated |
| `SAMARIUM_LOG_FORMAT` / `_LEVEL` | `text`, `INFO` | `json` in Lambda |
| `BEDROCK_MODEL_ID` | empty | Empty = AI uses built-in summaries |
| `BEDROCK_REGION` | `AWS_REGION` | Override the Bedrock region |
| `BEDROCK_READ_TIMEOUT_S`, `BEDROCK_MAX_ATTEMPTS` | `25`, `2` | In Lambda: `15`, `1`, so a slow model falls back before API Gateway's 30 s limit |
| `AWS_REGION`, `AWS_PROFILE` | | Standard AWS settings. In Lambda the role supplies credentials. |

Frontend (`frontend/.env.example`): `VITE_API_BASE_URL`, `VITE_POLL_MS`. These end up in public JavaScript: nothing secret.

## IAM: least privilege

The Lambda role (`ApiRole` in `template.yaml`) has only:

| Permission | Resources | Why |
|---|---|---|
| `dynamodb:Query`, `GetItem` | Topology tables and the `by-destination` index | Load the topology. **Read-only.** |
| `dynamodb:Query`, `PutItem` | `SimulationHistory` | Read the latest snapshot, append a new one. **No delete or update: history cannot be erased through the API.** |
| `dynamodb:Query`, `PutItem`, `DeleteItem`, `BatchWriteItem` | `Incidents`, `DispatchAssignments` and their indexes | Write the projections |
| `logs:CreateLogStream`, `PutLogEvents` | Its own log group only | Logging |
| `bedrock:InvokeModel` | The one inference profile and the one model (three statements AWS requires for a global profile) | Converse calls |

No `Scan`, no table administration, no `*` actions or resources. Tests (`backend/tests/test_template.py`) fail if any of that changes. Your own deploy identity needs CloudFormation, IAM role creation, Lambda, API Gateway, DynamoDB, CloudWatch, SNS and S3 rights; `PowerUserAccess` plus IAM role management is a common way to get there.

## Monitoring

- **Logs:** `/aws/lambda/<app>-<stage>-api`, one JSON object per line: `{"ts","level","msg":"request","method","path","status","ms","request_id"}`. Bodies, headers and query strings are never logged. Storage errors log `operation` and AWS `code`; those details are never returned to users.
- **Logs Insights:** `fields @timestamp, path, status, ms | filter msg = 'request' and status >= 500 | sort @timestamp desc`
- **Alarms** (email via `AlarmEmail`): app errors logged, Lambda errors, throttles, p95 duration over 15 s, API 5xx, DynamoDB write throttling.
- **Dashboard:** API traffic and latency, Lambda, DynamoDB capacity, latest errors.

## Local development (no AWS needed)

| Mode | How | Needs |
|---|---|---|
| A. Default | `uvicorn app.main:app --reload` | Nothing. State in `.data/simulation.json`. |
| B. DynamoDB locally | `moto_server -p 8001`, then set `SAMARIUM_STORAGE=dynamodb SAMARIUM_DDB_ENDPOINT=http://127.0.0.1:8001 SAMARIUM_DDB_TABLE_PREFIX=dev- AWS_DEFAULT_REGION=ap-south-1 AWS_ACCESS_KEY_ID=x AWS_SECRET_ACCESS_KEY=x`, run `python -m app.deploy.seed --create-tables`, then start uvicorn | `pip install "moto[server]"`. (Amazon's DynamoDB Local in Docker works the same way, untested here.) |
| C. Real Bedrock from your laptop | Set `BEDROCK_MODEL_ID` and your normal AWS credentials | An AWS account |

The tests never touch AWS: `cd backend && python -m pytest`.

## Operating it

- **Reset:** the app's "Clear all failures" button resets that visitor's own simulation, or use a new `SimulationId` to start everyone afresh.
- **Backups:** point-in-time recovery is on for the state tables.
- **Change the topology:** edit `backend/app/data/seed.json`, run the seed command, then bump any Lambda setting so warm containers reload it.
- **Tear down:** `sam delete`. Tables with `DeletionProtection=true` must be unprotected first. Delete the Amplify app separately.

## Security and limits, honestly

- **The API has no authentication.** Anyone who has the URL can change the simulation and cause Bedrock charges. Throttling (25 requests/s, burst 50 overall, and a separate 3 requests/s, burst 6 for `/api/ai/*`, shared by all callers), size-limited chat input and a capped output length reduce the risk; they do not remove it. The AI limit caps spend; it cannot stop one caller using all of it. Before sharing the URL widely, add an authorizer (Cognito/JWT or IAM) or AWS WAF, and set an AWS Budget alarm. CORS restricts browsers, not attackers.
- **Each visitor gets their own simulation.** The deployed web app sends a random session id (kept in the browser's localStorage) and the API stores that visitor's state under `<SimulationId>~<session id>`, so one person's Reset never changes another's screen. Requests without a session id (curl, local development) use the shared `SimulationId` simulation. Clearing browser data starts a new simulation; the old one stays in DynamoDB until `HistoryTtlDays` removes it. Set `VITE_STATE_SCOPE=shared` at build time if you want everyone on one shared board instead. Concurrent edits to one simulation are detected (409), not merged.
- Polling costs one small read per client per `VITE_POLL_MS`; at 5 s that is cents per month for a classroom.
- Data is fictional and is not a real-world engineering prediction (the app says so on every page).

## Troubleshooting

| Symptom | Likely cause and fix |
|---|---|
| API returns 503 "table was not found" | Seed not run, or `SAMARIUM_DDB_TABLE_PREFIX` differs from the stack's `TablePrefix` output |
| 503 "No topology ... found" | Run `python -m app.deploy.seed` |
| 503 "AWS denied access to DynamoDB" | Role changed or table names differ from the template; redeploy the stack |
| Browser shows a CORS error | `CorsOrigins` must exactly match the Amplify origin, scheme included, no trailing slash |
| Header chip says "AI: built-in summaries" | `BedrockModelId` is empty, or the first Bedrock call failed: open the analysis panel for the reason, or check Logs for `AccessDeniedException` (model access, region, or IAM) |
| 409 "changed by someone else" | Two writers at once; repeat the action |
| `sam build` fails on Python version | Use `sam build --use-container` |
| Amplify build can't find `package.json` | Set `AMPLIFY_MONOREPO_APP_ROOT=frontend` |
