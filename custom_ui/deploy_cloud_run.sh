#!/usr/bin/env bash
# ==============================================================================
# Deploy Cymbal FiberNet Custom UI to Google Cloud Run
# - Prompts for GCP Project ID
# - Prompts for Service Account name (with default + GCP naming validation loop)
# - Creates the Service Account and grants required IAM roles
# - Deploys custom_ui to Cloud Run attached to that Service Account
# ==============================================================================

set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
cd "$SCRIPT_DIR"

DEFAULT_SA_NAME="telcom-custom-ui-sa"
DEFAULT_REGION="us-central1"
DEFAULT_SERVICE_NAME="telcom-custom-ui"

echo "=================================================================="
echo "  Cymbal FiberNet Custom UI — Cloud Run Deployment Setup"
echo "=================================================================="

# ------------------------------------------------------------------------------
# 1. Get & Validate GCP Project ID
# ------------------------------------------------------------------------------
PROJECT_ID="${1:-}"
while [[ -z "$PROJECT_ID" ]]; do
  read -r -p "Enter your GCP Project ID: " PROJECT_ID
  PROJECT_ID="$(echo "$PROJECT_ID" | xargs)"
  if [[ -z "$PROJECT_ID" ]]; then
    echo "  [!] GCP Project ID cannot be empty. Please try again."
  fi
done

# ------------------------------------------------------------------------------
# 2. Get & Validate Service Account Name (with default on Enter)
#    GCP Service Account ID rule:
#      - 6 to 30 characters
#      - Lowercase letters, digits, and hyphens only
#      - Must start with a lowercase letter and end with a letter or digit
# ------------------------------------------------------------------------------
SA_REGEX='^[a-z][a-z0-9-]{4,28}[a-z0-9]$'
SA_NAME=""

while true; do
  read -r -p "Enter Service Account name [${DEFAULT_SA_NAME}]: " INPUT_SA_NAME
  INPUT_SA_NAME="$(echo "$INPUT_SA_NAME" | xargs)"

  if [[ -z "$INPUT_SA_NAME" ]]; then
    SA_NAME="$DEFAULT_SA_NAME"
  else
    SA_NAME="$INPUT_SA_NAME"
  fi

  if [[ "$SA_NAME" =~ $SA_REGEX ]]; then
    break
  else
    echo "  [!] Invalid Service Account name: '$SA_NAME'"
    echo "      Must be 6-30 chars, start with a lowercase letter, contain only"
    echo "      lowercase letters, numbers, or hyphens (-), and end with a letter/number."
  fi
done

# Optional Region & Cloud Run Service Name prompts (with defaults on Enter)
read -r -p "Enter Cloud Run Region [${DEFAULT_REGION}]: " INPUT_REGION
REGION="$(echo "${INPUT_REGION:-$DEFAULT_REGION}" | xargs)"

read -r -p "Enter Cloud Run Service Name [${DEFAULT_SERVICE_NAME}]: " INPUT_SERVICE_NAME
SERVICE_NAME="$(echo "${INPUT_SERVICE_NAME:-$DEFAULT_SERVICE_NAME}" | xargs)"

SA_EMAIL="${SA_NAME}@${PROJECT_ID}.iam.gserviceaccount.com"

echo ""
echo "------------------------------------------------------------------"
echo "  Target GCP Project : ${PROJECT_ID}"
echo "  Service Account    : ${SA_EMAIL}"
echo "  Cloud Run Service  : ${SERVICE_NAME} (${REGION})"
echo "------------------------------------------------------------------"
echo ""

# ------------------------------------------------------------------------------
# 3. Enable Required Cloud Run / Build APIs & Create Service Account
# ------------------------------------------------------------------------------
echo "[Step 1/3] Enabling Cloud Run & Cloud Build APIs and checking Service Account '${SA_NAME}'..."
gcloud services enable \
  run.googleapis.com \
  cloudbuild.googleapis.com \
  artifactregistry.googleapis.com \
  iam.googleapis.com \
  --project="$PROJECT_ID"

if gcloud iam service-accounts describe "$SA_EMAIL" --project="$PROJECT_ID" >/dev/null 2>&1; then
  echo "  -> Service Account ${SA_EMAIL} already exists."
else
  gcloud iam service-accounts create "$SA_NAME" \
    --project="$PROJECT_ID" \
    --display-name="Cymbal Telecom Custom UI Cloud Run Service Account" \
    --description="Service Account for the Telecom Custom UI & Admin Console on Cloud Run"
  echo "  -> Created Service Account ${SA_EMAIL}."
  # Brief pause to allow IAM propagation before binding roles
  sleep 3
fi

# ------------------------------------------------------------------------------
# 4. Grant Required IAM Roles to the Service Account
# ------------------------------------------------------------------------------
echo ""
echo "[Step 2/3] Granting required IAM roles to ${SA_EMAIL}..."

REQUIRED_ROLES=(
  "roles/aiplatform.admin"
  "roles/storage.objectAdmin"
  "roles/bigquery.jobUser"
  "roles/bigquery.dataEditor"
  "roles/serviceusage.serviceUsageConsumer"
)

for ROLE in "${REQUIRED_ROLES[@]}"; do
  echo "  -> Binding ${ROLE}..."
  gcloud projects add-iam-policy-binding "$PROJECT_ID" \
    --member="serviceAccount:${SA_EMAIL}" \
    --role="$ROLE" \
    --condition=None \
    --quiet >/dev/null
done

echo "  -> All IAM roles granted."

# ------------------------------------------------------------------------------
# 5. Deploy custom_ui to Cloud Run using the Service Account
# ------------------------------------------------------------------------------
echo ""
echo "[Step 3/3] Deploying '${SERVICE_NAME}' to Cloud Run..."

gcloud run deploy "$SERVICE_NAME" \
  --source . \
  --project "$PROJECT_ID" \
  --region "$REGION" \
  --service-account "$SA_EMAIL" \
  --set-env-vars="GCP_PROJECT_ID=${PROJECT_ID},GCP_LOCATION=${REGION}" \
  --allow-unauthenticated \
  --no-invoker-iam-check \
  --timeout=300 \
  --max-instances=1

echo ""
echo "=================================================================="
echo "  Deployment Complete!"
echo "=================================================================="
