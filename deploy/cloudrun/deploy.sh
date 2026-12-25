#!/usr/bin/env bash
# Deploy PharmCare to Google Cloud Run.
#
#   ./deploy/cloudrun/deploy.sh YOUR_PROJECT_ID [region]
#
# Needs the gcloud CLI, signed in (gcloud auth login), and a project with a
# billing account attached. Google requires that for the free tier even
# though this configuration is sized to stay inside it. Cloud Shell in the
# browser has gcloud already.
set -euo pipefail

PROJECT="${1:-}"
REGION="${2:-us-central1}"
SERVICE="pharmcare"
SECRET="pharmcare-secret"

if [ -z "$PROJECT" ]; then
  echo "usage: $0 PROJECT_ID [region]" >&2; exit 1
fi
command -v gcloud >/dev/null || { echo "gcloud is not installed: https://cloud.google.com/sdk/docs/install" >&2; exit 1; }
[ -f Dockerfile ] || { echo "run this from the repository root" >&2; exit 1; }

gcloud config set project "$PROJECT" >/dev/null
echo "Enabling services (first run takes a minute)"
gcloud services enable run.googleapis.com cloudbuild.googleapis.com \
  artifactregistry.googleapis.com secretmanager.googleapis.com

if ! gcloud secrets describe "$SECRET" >/dev/null 2>&1; then
  echo "Creating the session secret"
  openssl rand -base64 32 | tr -d '\n' | gcloud secrets create "$SECRET" --data-file=-
fi
NUMBER="$(gcloud projects describe "$PROJECT" --format='value(projectNumber)')"
gcloud secrets add-iam-policy-binding "$SECRET" \
  --member="serviceAccount:${NUMBER}-compute@developer.gserviceaccount.com" \
  --role="roles/secretmanager.secretAccessor" >/dev/null

echo "Building and deploying (the first build takes several minutes)"
gcloud run deploy "$SERVICE" \
  --source . \
  --region "$REGION" \
  --memory 2Gi \
  --cpu 1 \
  --no-cpu-throttling \
  --timeout 900 \
  --concurrency 40 \
  --min-instances 0 \
  --max-instances 1 \
  --set-env-vars APP_ENV=production,MAX_CONCURRENT_JOBS=2,TRUST_PROXY=true,RATE_LIMIT_PER_HOUR=20 \
  --set-secrets "SECRET_KEY=${SECRET}:latest" \
  --allow-unauthenticated

URL="$(gcloud run services describe "$SERVICE" --region "$REGION" --format='value(status.url)')"
echo
echo "Deployed: $URL"
echo "Health:"
curl -fsS "$URL/healthz" || echo "  (health check failed; see: gcloud run services logs read $SERVICE --region $REGION)"
echo
echo
echo "Set a budget alert so nothing can surprise you:"
echo "  https://console.cloud.google.com/billing/budgets"
