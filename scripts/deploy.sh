#!/usr/bin/env bash
# Deploys the GridSentry backend to AWS (Lambda + API Gateway + DynamoDB + CloudWatch, Bedrock for AI), loads the topology,
# then tests the LIVE API. Run it from your own machine with your own AWS login. No credentials are stored or printed.
#
#   CORS_ORIGINS=https://main.d1abc.amplifyapp.com ./scripts/deploy.sh
#   CORS_ORIGINS=http://localhost:5173 ./scripts/deploy.sh        # first deploy, before the website exists
#
# Settings (environment variables):
#   CORS_ORIGINS   required  exact website origin(s), comma separated, https (localhost allowed for testing)
#   AWS_REGION     default ap-south-1 (or AWS_DEFAULT_REGION)
#   STACK_NAME     default gridsentry-prod
#   APP_NAME       default gridsentry         STAGE  default prod
#   BEDROCK_MODEL_ID  default global.amazon.nova-2-lite-v1:0   (set to "none" to turn AI off)
#   ENABLE_DOCS    default false (true publishes <ApiUrl>/docs)
#   ALARM_EMAIL    optional
#   ASSUME_YES=1   skip the confirmation question
#   PYTHON         interpreter with backend/requirements-dev.txt installed (used to load the topology)
set -euo pipefail

cd "$(dirname "$0")/.."
REGION="${AWS_REGION:-${AWS_DEFAULT_REGION:-ap-south-1}}"
STACK="${STACK_NAME:-gridsentry-prod}"
APP="${APP_NAME:-gridsentry}"; STAGE="${STAGE:-prod}"
MODEL="${BEDROCK_MODEL_ID:-global.amazon.nova-2-lite-v1:0}"
DOCS="${ENABLE_DOCS:-false}"
PY="${PYTHON:-python3}"
[ "$MODEL" = "none" ] && MODEL=""

say()  { printf '\n\033[1m== %s\033[0m\n' "$*"; }
fail() { printf '\nERROR: %s\n' "$*" >&2; exit 1; }

say "1. Checking tools and settings"
for tool in aws sam "$PY"; do command -v "$tool" >/dev/null || fail "'$tool' is not installed. See docs/DEPLOYMENT.md, Prerequisites."; done
[ -n "${CORS_ORIGINS:-}" ] || fail "CORS_ORIGINS is not set. Example: CORS_ORIGINS=https://main.d1abc.amplifyapp.com (use http://localhost:5173 for a first deploy)."
case "$CORS_ORIGINS" in *"*"*|*" "*|*/) fail "CORS_ORIGINS must be exact origins with no '*', spaces or trailing slash: '$CORS_ORIGINS'";; esac
IDENTITY="$(aws sts get-caller-identity --region "$REGION" --query '[Account,Arn]' --output text 2>&1)" \
  || fail "AWS login not working: $IDENTITY. Run 'aws configure sso' (or set AWS_PROFILE) first."
echo "AWS identity : $IDENTITY"
echo "Region       : $REGION"
echo "Stack        : $STACK   (app $APP, stage $STAGE)"
echo "CORS origins : $CORS_ORIGINS"
echo "Bedrock model: ${MODEL:-<AI off, built-in summaries>}"
echo "API docs     : $DOCS"
if [ -n "$MODEL" ]; then
  FOUNDATION="${MODEL#global.}"
  aws bedrock get-foundation-model --model-identifier "$FOUNDATION" --region "$REGION" >/dev/null 2>&1 \
    && echo "Bedrock      : model '$FOUNDATION' exists in $REGION" \
    || echo "WARNING      : could not confirm model '$FOUNDATION' in $REGION (no permission, or not offered there). The API still deploys; AI falls back to built-in summaries until model access is enabled in the Bedrock console."
fi
if [ "${ASSUME_YES:-0}" != "1" ]; then read -r -p "Deploy to the account above? [y/N] " ok; [ "$ok" = "y" ] || fail "Cancelled."; fi

say "2. Validating the template"
sam validate --lint --region "$REGION"

say "3. Building"
if "$PY" -c 'import sys; sys.exit(0 if sys.version_info[:2]==(3,13) else 1)' 2>/dev/null; then sam build; else echo "Python 3.13 not found: building in a container (needs Docker)"; sam build --use-container; fi

say "4. Deploying (CloudFormation creates tables, role, function, API, alarms)"
sam deploy --stack-name "$STACK" --region "$REGION" --capabilities CAPABILITY_IAM --resolve-s3 --no-fail-on-empty-changeset \
  --parameter-overrides "AppName=$APP" "Stage=$STAGE" "CorsOrigins=$CORS_ORIGINS" "BedrockModelId=$MODEL" "EnableDocs=$DOCS" "AlarmEmail=${ALARM_EMAIL:-}"

out() { aws cloudformation describe-stacks --stack-name "$STACK" --region "$REGION" --query "Stacks[0].Outputs[?OutputKey=='$1'].OutputValue" --output text; }
API_URL="$(out ApiUrl)"; PREFIX="$(out TablePrefix)"
[ -n "$API_URL" ] && [ "$API_URL" != "None" ] || fail "The stack finished but has no ApiUrl output. Check the CloudFormation console."

say "5. Loading the topology (once; safe to repeat)"
( cd backend && AWS_REGION="$REGION" SAMARIUM_STORAGE=dynamodb SAMARIUM_DDB_TABLE_PREFIX="$PREFIX" "$PY" -m app.deploy.seed )

say "6. Testing the live API"
ORIGIN_ARG=(); case "$CORS_ORIGINS" in *,*) ;; *) ORIGIN_ARG=(--origin "$CORS_ORIGINS");; esac
DOCS_ARG=(--expect-docs no); [ "$DOCS" = "true" ] && DOCS_ARG=(--expect-docs yes)
BEDROCK_ARG=(); [ -n "$MODEL" ] && BEDROCK_ARG=(--require-bedrock)
"$PY" scripts/verify_deployment.py "$API_URL" "${ORIGIN_ARG[@]}" "${DOCS_ARG[@]}" "${BEDROCK_ARG[@]}" || {
  echo; echo "The live test failed. Nothing is rolled back. Read the FAIL lines above, and the logs: $(out LogGroup)"
  echo "If the only FAIL is the Bedrock line, the API itself works: enable model access for '$MODEL' in the Bedrock console (region $REGION), then re-run: $PY scripts/verify_deployment.py $API_URL --require-bedrock"
  exit 1; }

say "Done. The API is live and passed every check."
echo "API URL      : $API_URL"
echo "Health check : $(out HealthUrl)"
[ "$DOCS" = "true" ] && echo "API docs     : $(out DocsUrl)"
echo "Dashboard    : $(out DashboardUrl)"
echo "Next: set VITE_API_BASE_URL=$API_URL in Amplify, then redeploy this stack with CORS_ORIGINS set to the Amplify URL."
