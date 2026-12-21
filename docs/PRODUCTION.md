# GridSentry: production readiness

This is the checklist for putting GridSentry on the public internet. The step-by-step AWS procedure is in [DEPLOYMENT.md](DEPLOYMENT.md).

## What is in the repository

| Part | Where | Production use |
|---|---|---|
| API (FastAPI) | `backend/` | AWS Lambda (`template.yaml`, recommended) or any container host (`backend/Dockerfile`, `python -m app.serve`) |
| Website (React, Vite) | `frontend/` | Static files. AWS Amplify (`amplify.yml`) or any static host |
| Infrastructure | `template.yaml` | DynamoDB tables, Lambda, API Gateway, IAM role, CloudWatch |
| Checks | `backend/tests`, `qa/`, `.github/workflows/ci.yml` | Unit tests, browser and API tests, CI |

## Build instructions

**API on Lambda**

```bash
cp samconfig.example.toml samconfig.toml     # git-ignored; set CorsOrigins and the region
sam build && sam deploy --guided
cd backend && pip install -r requirements-dev.txt
AWS_REGION=... SAMARIUM_STORAGE=dynamodb SAMARIUM_DDB_TABLE_PREFIX=<TablePrefix output> python -m app.deploy.seed
```

**API as a container** (needs Docker; the image has not been built in this repository's checks, see blockers)

```bash
cd backend
docker build -t gridsentry-api .
docker run -p 8000:8000 --env-file my-production.env gridsentry-api     # my-production.env: copy of .env.production.example, not committed
```

Without Docker: `pip install -r requirements.txt -r requirements-server.txt && python -m app.serve`. It checks the configuration first and prints one clear line if something is wrong.

**Website**

```bash
cd frontend
npm ci
VITE_API_BASE_URL=https://<api-id>.execute-api.<region>.amazonaws.com VITE_POLL_MS=5000 npm run build:production
# static files are in frontend/dist
```

`build:production` stops the build if the API address is missing, is not https, has a path or trailing slash, or if any `VITE_*` variable looks like a secret.

**Routing and refresh.** The site uses hash addresses (`/#/crews`), so a refresh or a pasted deep link always loads `index.html` and needs no server rewrite rules. Unknown addresses open the overview.

## Environment variables

Templates: `backend/.env.example` (development), `backend/.env.production.example`, `frontend/.env.example`, `frontend/.env.production.example`.

| Variable | Where | Production value |
|---|---|---|
| `VITE_API_BASE_URL` | website build | **Required.** `https://` API address, no trailing slash |
| `VITE_POLL_MS` | website build | `5000` |
| `VITE_STATE_SCOPE` | website build | `visitor` (each browser gets its own simulation) |
| `SAMARIUM_ENV` | API | `production` (automatic on Lambda) |
| `SAMARIUM_CORS_ORIGINS` | API | **Required in production.** Exact `https://` website origin(s) |
| `SAMARIUM_STORAGE` | API | `dynamodb` |
| `SAMARIUM_DDB_TABLE_PREFIX`, `SAMARIUM_TOPOLOGY_ID`, `SAMARIUM_SIMULATION_ID`, `SAMARIUM_HISTORY_TTL_DAYS` | API | see `.env.production.example` |
| `SAMARIUM_MAX_BODY_BYTES` | API | `65536` (larger requests get HTTP 413) |
| `SAMARIUM_ENABLE_DOCS` | API | `false` in production (default) |
| `BEDROCK_MODEL_ID` | API | e.g. `global.amazon.nova-2-lite-v1:0`, or empty for built-in summaries |
| `PORT`, `HOST`, `WEB_CONCURRENCY` | container only | more than 1 worker requires DynamoDB |

## Required deployment secrets

**The application itself needs no secrets.** Nothing in the repository, the website bundle or the template is secret, and none may be added.

| What | Needed for | Where it lives |
|---|---|---|
| AWS credentials of the person deploying | `sam deploy`, seeding the topology | Your own machine (`aws configure sso` or a profile). Never in the repository |
| Lambda's AWS permissions | DynamoDB and Bedrock at runtime | The IAM role created by `template.yaml`. No access keys exist |
| (Optional) GitHub repository secrets | Only if you later add automated deployment from GitHub | GitHub Actions secrets. `ci.yml` needs none |
| (Optional) `AlarmEmail` | Alarm notifications | A stack parameter. It is an address, not a secret |

Do not set `AWS_ACCESS_KEY_ID` or `AWS_SECRET_ACCESS_KEY` on any production service.

## Security controls in place

- CORS allows only the exact origins you list. `*`, paths and trailing slashes are rejected. Production origins must be `https` (localhost is allowed for testing). In production the API refuses to start without them.
- Request bodies over 64 KB get HTTP 413 before they are read (declared or streamed). Chat questions, ids and times are length and range checked by the API's schemas, and unknown fields are rejected.
- Responses carry `X-Content-Type-Options`, `X-Frame-Options`, `Referrer-Policy`, `Cache-Control: no-store`, a restrictive `Content-Security-Policy` and (in production) HSTS. The server does not announce its software.
- Errors return a plain sentence. Stack traces, table names, ARNs and account ids stay in the server log (tested with injected AWS errors).
- `/docs`, `/redoc` and `/openapi.json` are off in production.
- API Gateway throttling: 25 requests/s overall and 3 requests/s for the AI routes (which cost money).
- IAM is least privilege and covered by tests. The topology tables are read-only for the API.
- Git: `.gitignore` excludes `.env*` (except the `*.example` templates), `samconfig.toml`, `.data/`, build output and caches. A dry run of `git add -A` with planted secret files committed none of them, and a secret scan of everything that would be committed found nothing.

## Remaining deployment blockers

1. **Nothing has been deployed.** There is no AWS account in the build environment, so Lambda, API Gateway, DynamoDB, Amplify, CloudWatch alarms, real Bedrock calls and `sam build/deploy` are untested. Run the smoke test in DEPLOYMENT.md step 3 and 5 after deploying.
2. **Model access in the AWS account.** Bedrock model access must be enabled for the chosen model in your region, or the AI features fall back to built-in summaries (the app still works).
3. **The Docker image has not been built** (no Docker daemon was available). The same start-up path (`python -m app.serve` in an environment with only the production requirements) was tested.
4. **The API has no user authentication.** Anyone with the URL can use it. Throttling, size limits and per-visitor simulations reduce the impact; they do not remove it. Add an AWS WAF rule or an authorizer before sharing the URL widely, and set an AWS Budget alarm for Bedrock.
5. **The first deploy needs a placeholder origin.** The Amplify URL does not exist until the website is deployed, so deploy the API with `CorsOrigins=http://localhost:5173`, then redeploy with the real origin (DEPLOYMENT.md, step 4).
6. **The website's own headers** are set by `amplify.yml` (HSTS, nosniff, frame options, referrer policy). They cannot be verified until the site is hosted. No Content-Security-Policy is set for the website because the graph library needs inline styles.
7. **CI** (`.github/workflows/ci.yml`) has not run, because the repository is not on GitHub yet.
