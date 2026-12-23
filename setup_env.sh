#!/usr/bin/env bash
# ==============================================================================
# End-to-End GCP Environment Setup & Config Updater for Telecom Telemetry Agent
#
# Performs:
#   Step 1: Enables required GCP APIs + BigQuery MCP server
#   Step 2: Creates the Artifact & Staging GCS buckets
#   Step 3: Creates the BigQuery dataset, loads data/naas_circuit_daily_telemetry.csv,
#           and creates the telemetry_analysis_results table
#   Step 4: Prompts for remaining agent/Jira settings and updates telcom_demo_a2a/config.py
# ==============================================================================

set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
DATA_CSV="${SCRIPT_DIR}/data/naas_circuit_daily_telemetry.csv"
CONFIG_FILE="${SCRIPT_DIR}/telcom_demo_a2a/config.py"

echo "=============================================================================="
echo " Telecom Telemetry Assistant — GCP Project & Environment Setup"
echo "=============================================================================="

# ------------------------------------------------------------------------------
# 0. Collect Primary GCP & Bucket Inputs (via CLI args or interactive prompt)
# ------------------------------------------------------------------------------
GCP_PROJECT_ID="${1:-}"
GCP_LOCATION="${2:-}"
BUCKET_NAME="${3:-}"

if [[ -z "${GCP_PROJECT_ID}" ]]; then
  read -r -p "Enter GCP Project ID: " GCP_PROJECT_ID
fi
if [[ -z "${GCP_PROJECT_ID}" ]]; then
  echo "Error: GCP Project ID is required." >&2
  exit 1
fi

if [[ -z "${GCP_LOCATION}" ]]; then
  read -r -p "Enter GCP Location [default: us-central1]: " GCP_LOCATION
  GCP_LOCATION="${GCP_LOCATION:-us-central1}"
fi

if [[ -z "${BUCKET_NAME}" ]]; then
  read -r -p "Enter Artifact GCS Bucket Name (without gs://): " BUCKET_NAME
fi
BUCKET_NAME="${BUCKET_NAME#gs://}"
if [[ -z "${BUCKET_NAME}" ]]; then
  echo "Error: Artifact GCS Bucket Name is required." >&2
  exit 1
fi

DEFAULT_STAGING_BUCKET="${GCP_PROJECT_ID}-adk-staging"
read -r -p "Enter Staging GCS Bucket Name [default: ${DEFAULT_STAGING_BUCKET}]: " STAGING_BUCKET
STAGING_BUCKET="${STAGING_BUCKET:-${DEFAULT_STAGING_BUCKET}}"
STAGING_BUCKET="${STAGING_BUCKET#gs://}"

read -r -p "Enter BigQuery Dataset Name [default: telcom_demo]: " BQ_DATASET
BQ_DATASET="${BQ_DATASET:-telcom_demo}"

# ------------------------------------------------------------------------------
# Step 1: Enable Required GCP APIs & BigQuery MCP Server
# ------------------------------------------------------------------------------
echo ""
echo "=== [Step 1/4] Enabling GCP APIs & BigQuery MCP on project '${GCP_PROJECT_ID}' ==="
gcloud services enable \
  aiplatform.googleapis.com \
  bigquery.googleapis.com \
  storage.googleapis.com \
  serviceusage.googleapis.com \
  --project="${GCP_PROJECT_ID}"

echo "Enabling official BigQuery MCP service..."
gcloud beta services mcp enable bigquery.googleapis.com \
  --project="${GCP_PROJECT_ID}" || echo "Warning: Ensure gcloud beta components are installed for 'services mcp enable'."

# ------------------------------------------------------------------------------
# Step 2: Create GCS Buckets
# ------------------------------------------------------------------------------
echo ""
echo "=== [Step 2/4] Creating GCS Buckets ('gs://${BUCKET_NAME}' & 'gs://${STAGING_BUCKET}') ==="
for BKT in "${BUCKET_NAME}" "${STAGING_BUCKET}"; do
  if gcloud storage buckets describe "gs://${BKT}" --project="${GCP_PROJECT_ID}" >/dev/null 2>&1; then
    echo "Bucket gs://${BKT} already exists."
  else
    echo "Creating bucket gs://${BKT} in ${GCP_LOCATION}..."
    gcloud storage buckets create "gs://${BKT}" \
      --project="${GCP_PROJECT_ID}" \
      --location="${GCP_LOCATION}"
  fi
done

echo ""
echo "=== [Step 3/4] Creating BigQuery Dataset & Tables in '${GCP_PROJECT_ID}:${BQ_DATASET}' ==="
TELEMETRY_TABLE="naas_circuit_daily_telemetry"
RESULTS_TABLE="telemetry_analysis_results"

if [[ ! -f "${DATA_CSV}" ]]; then
  echo "Error: Synthetic CSV file not found at ${DATA_CSV}" >&2
  exit 1
fi

if command -v bq >/dev/null 2>&1; then
  if bq --project_id="${GCP_PROJECT_ID}" show --dataset "${GCP_PROJECT_ID}:${BQ_DATASET}" >/dev/null 2>&1; then
    echo "Dataset ${GCP_PROJECT_ID}:${BQ_DATASET} already exists."
  else
    echo "Creating dataset ${GCP_PROJECT_ID}:${BQ_DATASET}..."
    bq --project_id="${GCP_PROJECT_ID}" --location=US mk --dataset "${GCP_PROJECT_ID}:${BQ_DATASET}"
  fi

  echo "Loading ${DATA_CSV} into ${GCP_PROJECT_ID}:${BQ_DATASET}.${TELEMETRY_TABLE}..."
  SCHEMA="telemetry_date:DATE,account_id:STRING,org_name:STRING,industry:STRING,site_name:STRING,city:STRING,circuit_id:STRING,edge_router:STRING,port_interface:STRING,installed_optics:STRING,hardware_precheck:STRING,provisioned_gbps:INTEGER,max_capacity_gbps:INTEGER,daily_burst_rate_usd:INTEGER,ansible_playbook:STRING,downgrade_guardrail_gbps:FLOAT,peak_gbps:FLOAT,avg_gbps:FLOAT,utilization_pct:FLOAT,packet_drop_events:INTEGER"

  bq --project_id="${GCP_PROJECT_ID}" load \
    --replace \
    --source_format=CSV \
    --skip_leading_rows=1 \
    "${GCP_PROJECT_ID}:${BQ_DATASET}.${TELEMETRY_TABLE}" \
    "${DATA_CSV}" \
    "${SCHEMA}"

  echo "Creating output table ${GCP_PROJECT_ID}.${BQ_DATASET}.${RESULTS_TABLE}..."
  bq --project_id="${GCP_PROJECT_ID}" query --use_legacy_sql=false \
    "CREATE TABLE IF NOT EXISTS \`${GCP_PROJECT_ID}.${BQ_DATASET}.${RESULTS_TABLE}\` (
      user_request STRING,
      summary STRING,
      key_findings ARRAY<STRING>,
      detailed_description STRING,
      supporting_data STRING,
      created_at TIMESTAMP,
      chart_spec STRING
    )"
else
  echo "Using BigQuery REST API (bq CLI not found in PATH)..."
  TOKEN="$(gcloud auth print-access-token)"
  # 3A. Create dataset if not exists
  DS_CODE=$(curl -s -o /dev/null -w "%{http_code}" \
    -H "Authorization: Bearer ${TOKEN}" \
    -H "X-Goog-User-Project: ${GCP_PROJECT_ID}" \
    "https://bigquery.googleapis.com/bigquery/v2/projects/${GCP_PROJECT_ID}/datasets/${BQ_DATASET}")
  if [[ "${DS_CODE}" == "200" ]]; then
    echo "Dataset ${GCP_PROJECT_ID}:${BQ_DATASET} already exists."
  else
    echo "Creating dataset ${GCP_PROJECT_ID}:${BQ_DATASET}..."
    curl -sf -X POST \
      -H "Authorization: Bearer ${TOKEN}" \
      -H "Content-Type: application/json" \
      -H "X-Goog-User-Project: ${GCP_PROJECT_ID}" \
      "https://bigquery.googleapis.com/bigquery/v2/projects/${GCP_PROJECT_ID}/datasets" \
      -d "{\"datasetReference\": {\"projectId\": \"${GCP_PROJECT_ID}\", \"datasetId\": \"${BQ_DATASET}\"}, \"location\": \"US\"}" >/dev/null
  fi

  # 3B. Upload CSV to staging bucket and trigger a BigQuery Load Job via REST API
  CSV_GCS_URI="gs://${STAGING_BUCKET}/bq_bootstrap/${TELEMETRY_TABLE}.csv"
  echo "Uploading ${DATA_CSV} to ${CSV_GCS_URI} for BigQuery load..."
  gcloud storage cp "${DATA_CSV}" "${CSV_GCS_URI}" --project="${GCP_PROJECT_ID}" --quiet

  echo "Loading ${CSV_GCS_URI} into ${GCP_PROJECT_ID}:${BQ_DATASET}.${TELEMETRY_TABLE}..."
  LOAD_JOB_RESP=$(curl -sf -X POST \
    -H "Authorization: Bearer ${TOKEN}" \
    -H "Content-Type: application/json" \
    -H "X-Goog-User-Project: ${GCP_PROJECT_ID}" \
    "https://bigquery.googleapis.com/bigquery/v2/projects/${GCP_PROJECT_ID}/jobs" \
    -d "{
      \"configuration\": {
        \"load\": {
          \"sourceUris\": [\"${CSV_GCS_URI}\"],
          \"destinationTable\": {
            \"projectId\": \"${GCP_PROJECT_ID}\",
            \"datasetId\": \"${BQ_DATASET}\",
            \"tableId\": \"${TELEMETRY_TABLE}\"
          },
          \"sourceFormat\": \"CSV\",
          \"skipLeadingRows\": 1,
          \"writeDisposition\": \"WRITE_TRUNCATE\",
          \"schema\": {
            \"fields\": [
              {\"name\": \"telemetry_date\", \"type\": \"DATE\"},
              {\"name\": \"account_id\", \"type\": \"STRING\"},
              {\"name\": \"org_name\", \"type\": \"STRING\"},
              {\"name\": \"industry\", \"type\": \"STRING\"},
              {\"name\": \"site_name\", \"type\": \"STRING\"},
              {\"name\": \"city\", \"type\": \"STRING\"},
              {\"name\": \"circuit_id\", \"type\": \"STRING\"},
              {\"name\": \"edge_router\", \"type\": \"STRING\"},
              {\"name\": \"port_interface\", \"type\": \"STRING\"},
              {\"name\": \"installed_optics\", \"type\": \"STRING\"},
              {\"name\": \"hardware_precheck\", \"type\": \"STRING\"},
              {\"name\": \"provisioned_gbps\", \"type\": \"INTEGER\"},
              {\"name\": \"max_capacity_gbps\", \"type\": \"INTEGER\"},
              {\"name\": \"daily_burst_rate_usd\", \"type\": \"INTEGER\"},
              {\"name\": \"ansible_playbook\", \"type\": \"STRING\"},
              {\"name\": \"downgrade_guardrail_gbps\", \"type\": \"FLOAT\"},
              {\"name\": \"peak_gbps\", \"type\": \"FLOAT\"},
              {\"name\": \"avg_gbps\", \"type\": \"FLOAT\"},
              {\"name\": \"utilization_pct\", \"type\": \"FLOAT\"},
              {\"name\": \"packet_drop_events\", \"type\": \"INTEGER\"}
            ]
          }
        }
      }
    }")
  JOB_ID=$(echo "${LOAD_JOB_RESP}" | python3 -c "import sys, json; print(json.load(sys.stdin)['jobReference']['jobId'])")
  while true; do
    JOB_STATUS=$(curl -sf \
      -H "Authorization: Bearer ${TOKEN}" \
      -H "X-Goog-User-Project: ${GCP_PROJECT_ID}" \
      "https://bigquery.googleapis.com/bigquery/v2/projects/${GCP_PROJECT_ID}/jobs/${JOB_ID}?location=US")
    STATE=$(echo "${JOB_STATUS}" | python3 -c "import sys, json; print(json.load(sys.stdin).get('status', {}).get('state', ''))")
    if [[ "${STATE}" == "DONE" ]]; then
      ERR=$(echo "${JOB_STATUS}" | python3 -c "import sys, json; print(json.load(sys.stdin).get('status', {}).get('errorResult', ''))")
      if [[ -n "${ERR}" ]]; then
        echo "Error in BigQuery load job: ${ERR}" >&2
        exit 1
      fi
      echo "Successfully loaded ${GCP_PROJECT_ID}:${BQ_DATASET}.${TELEMETRY_TABLE}."
      break
    fi
    sleep 2
  done

  # 3C. Create output table via BigQuery REST API query
  echo "Creating output table ${GCP_PROJECT_ID}.${BQ_DATASET}.${RESULTS_TABLE}..."
  curl -sf -X POST \
    -H "Authorization: Bearer ${TOKEN}" \
    -H "Content-Type: application/json" \
    -H "X-Goog-User-Project: ${GCP_PROJECT_ID}" \
    "https://bigquery.googleapis.com/bigquery/v2/projects/${GCP_PROJECT_ID}/queries" \
    -d "{
      \"query\": \"CREATE TABLE IF NOT EXISTS \`${GCP_PROJECT_ID}.${BQ_DATASET}.${RESULTS_TABLE}\` (user_request STRING, summary STRING, key_findings ARRAY<STRING>, detailed_description STRING, supporting_data STRING, created_at TIMESTAMP, chart_spec STRING)\",
      \"useLegacySql\": false
    }" >/dev/null
  echo "Created ${GCP_PROJECT_ID}.${BQ_DATASET}.${RESULTS_TABLE}."
fi

# ------------------------------------------------------------------------------
# Step 4: Prompt for Remaining Variables & Update telcom_demo/config.py
# ------------------------------------------------------------------------------
echo ""
echo "=== [Step 4/4] Configuring Remaining Agent, A2A NL2SQL, & Jira Settings ==="
read -r -p "Enter Default Model Name [default: gemini-helium]: " MODEL_NAME
MODEL_NAME="${MODEL_NAME:-gemini-helium}"

A2A_NL2SQL_AGENT_CARD_URL=""
A2A_NL2SQL_ENDPOINT_URL=""
while [[ -z "${A2A_NL2SQL_AGENT_CARD_URL}" || -z "${A2A_NL2SQL_ENDPOINT_URL}" ]]; do
  read -r -p "Enter Deployed A2A NL2SQL Agent (Resource Name 'projects/.../locations/.../reasoningEngines/...', Engine ID, or URL): " A2A_RESOURCE_INPUT
  A2A_RESOURCE_INPUT="$(echo "${A2A_RESOURCE_INPUT}" | xargs)"
  if [[ -z "${A2A_RESOURCE_INPUT}" ]]; then
    echo "Error: Deployed A2A NL2SQL Agent information is required." >&2
    continue
  fi

  if [[ "${A2A_RESOURCE_INPUT}" =~ ^projects/([^/]+)/locations/([^/]+)/reasoningEngines/([^/]+)$ ]]; then
    A2A_LOC="${BASH_REMATCH[2]}"
    A2A_BASE="https://${A2A_LOC}-aiplatform.googleapis.com/v1beta1/${A2A_RESOURCE_INPUT}/a2a"
    A2A_NL2SQL_AGENT_CARD_URL="${A2A_BASE}/v1/card"
    A2A_NL2SQL_ENDPOINT_URL="${A2A_BASE}"
  elif [[ "${A2A_RESOURCE_INPUT}" =~ ^[0-9]+$ ]]; then
    A2A_BASE="https://${GCP_LOCATION}-aiplatform.googleapis.com/v1beta1/projects/${GCP_PROJECT_ID}/locations/${GCP_LOCATION}/reasoningEngines/${A2A_RESOURCE_INPUT}/a2a"
    A2A_NL2SQL_AGENT_CARD_URL="${A2A_BASE}/v1/card"
    A2A_NL2SQL_ENDPOINT_URL="${A2A_BASE}"
  elif [[ "${A2A_RESOURCE_INPUT}" == http* ]]; then
    if [[ "${A2A_RESOURCE_INPUT}" == */v1/card ]]; then
      A2A_NL2SQL_AGENT_CARD_URL="${A2A_RESOURCE_INPUT}"
      A2A_NL2SQL_ENDPOINT_URL="${A2A_RESOURCE_INPUT%/v1/card}"
    else
      A2A_NL2SQL_ENDPOINT_URL="${A2A_RESOURCE_INPUT%/}"
      A2A_NL2SQL_AGENT_CARD_URL="${A2A_NL2SQL_ENDPOINT_URL}/v1/card"
    fi
  else
    echo "Error: Invalid format. Enter 'projects/<PROJECT>/locations/<LOCATION>/reasoningEngines/<ID>', numeric Engine ID, or A2A URL." >&2
  fi
done
echo "  -> A2A Endpoint URL   : ${A2A_NL2SQL_ENDPOINT_URL}"
echo "  -> A2A Agent Card URL : ${A2A_NL2SQL_AGENT_CARD_URL}"

read -r -p "Enter Jira Project Name [default: Cymbal Group]: " JIRA_PROJECT_NAME
JIRA_PROJECT_NAME="${JIRA_PROJECT_NAME:-Cymbal Group}"

read -r -p "Enter Jira Email: " JIRA_EMAIL
read -r -s -p "Enter Jira API Token: " JIRA_API_TOKEN
echo ""

read -r -p "Enter Jira MCP URL [default: https://mcp.atlassian.com/v2/mcp]: " JIRA_MCP_URL
JIRA_MCP_URL="${JIRA_MCP_URL:-https://mcp.atlassian.com/v2/mcp}"

BQ_TELEMETRY_TABLE_ID="${GCP_PROJECT_ID}.${BQ_DATASET}.${TELEMETRY_TABLE}"
BQ_TABLE_ID="${GCP_PROJECT_ID}.${BQ_DATASET}.${RESULTS_TABLE}"
BQ_MCP_URL="https://bigquery.googleapis.com/mcp"

echo "Updating ${CONFIG_FILE}..."
CONFIG_FILE="${CONFIG_FILE}" \
GCP_PROJECT_ID="${GCP_PROJECT_ID}" \
GCP_LOCATION="${GCP_LOCATION}" \
MODEL_NAME="${MODEL_NAME}" \
BUCKET_NAME="${BUCKET_NAME}" \
STAGING_BUCKET="${STAGING_BUCKET}" \
BQ_DATASET_ID="${BQ_DATASET}" \
BQ_TELEMETRY_TABLE_NAME="${TELEMETRY_TABLE}" \
BQ_TELEMETRY_TABLE_ID="${BQ_TELEMETRY_TABLE_ID}" \
BQ_TABLE_ID="${BQ_TABLE_ID}" \
BQ_MCP_URL="${BQ_MCP_URL}" \
A2A_NL2SQL_AGENT_CARD_URL="${A2A_NL2SQL_AGENT_CARD_URL}" \
A2A_NL2SQL_ENDPOINT_URL="${A2A_NL2SQL_ENDPOINT_URL}" \
JIRA_PROJECT_NAME="${JIRA_PROJECT_NAME}" \
JIRA_EMAIL="${JIRA_EMAIL}" \
JIRA_API_TOKEN="${JIRA_API_TOKEN}" \
JIRA_MCP_URL="${JIRA_MCP_URL}" \
python3 - <<'PYEOF'
import os
import re
from pathlib import Path

cfg_path = Path(os.environ["CONFIG_FILE"])
text = cfg_path.read_text(encoding="utf-8")

def replace_env_default(content: str, var_name: str, new_default: str) -> str:
    escaped = new_default.replace("\\", "\\\\").replace('"', '\\"')
    pattern = re.compile(
        rf'({var_name}\s*=\s*os\.getenv\(\s*["\x27]{var_name}["\x27]\s*,\s*)(?:(?:f?["\x27][^"\x27]*["\x27]\s*)+)(\))',
        re.MULTILINE,
    )
    return pattern.sub(rf'\g<1>"{escaped}"\g<2>', content)

for var in (
    "GCP_PROJECT_ID",
    "GCP_LOCATION",
    "MODEL_NAME",
    "BUCKET_NAME",
    "STAGING_BUCKET",
    "BQ_DATASET_ID",
    "BQ_TELEMETRY_TABLE_NAME",
    "BQ_TELEMETRY_TABLE_ID",
    "BQ_TABLE_ID",
    "BQ_MCP_URL",
    "A2A_NL2SQL_AGENT_CARD_URL",
    "A2A_NL2SQL_ENDPOINT_URL",
    "JIRA_PROJECT_NAME",
    "JIRA_EMAIL",
    "JIRA_API_TOKEN",
    "JIRA_MCP_URL",
):
    val = os.environ.get(var, "")
    if val:
        text = replace_env_default(text, var, val)

cfg_path.write_text(text, encoding="utf-8")
print(f"Successfully updated {cfg_path}")
PYEOF

echo ""
echo "=============================================================================="
echo " Setup Complete!"
echo " Next steps:"
echo "   1. source ./setup_venv.sh"
echo "   2. python create_memory_bank.py"
echo "   3. python deploy.py"
echo "   4. (Optional) ./Model_Armor_set_up/deploy_model_armor.sh"
echo "=============================================================================="
