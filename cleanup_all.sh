#!/usr/bin/env bash
# ==============================================================================
# Full GCP Project Teardown Script (No .venv Required)
# Automatically reads configuration from:
#   - telcom_demo_a2a/deployment_metadata.json
#   - telcom_demo_a2a/memory_bank_metadata.json
#   - telcom_demo_a2a/config.py
#
# Deletes:
#   1. Deployed Agent Reasoning Engine
#   2. Memory Bank Reasoning Engine
#   3. BigQuery Dataset (and all tables inside it)
#   4. GCS Artifact Bucket (and Staging Bucket)
# ==============================================================================

set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
DEPLOY_META="${SCRIPT_DIR}/telcom_demo_a2a/deployment_metadata.json"
MB_META="${SCRIPT_DIR}/telcom_demo_a2a/memory_bank_metadata.json"
CONFIG_FILE="${SCRIPT_DIR}/telcom_demo_a2a/config.py"

if [[ ! -f "${DEPLOY_META}" && ! -f "${MB_META}" && ! -f "${CONFIG_FILE}" ]]; then
  echo "Error: Could not find metadata or config files in ${SCRIPT_DIR}/telcom_demo_a2a/" >&2
  exit 1
fi

eval "$(python3 - "${DEPLOY_META}" "${MB_META}" "${CONFIG_FILE}" <<'PYEOF'
import json, re, sys
from pathlib import Path

deploy_meta_path = Path(sys.argv[1])
mb_meta_path = Path(sys.argv[2])
cfg_path = Path(sys.argv[3])

project_id = ""
region = "us-central1"
engine_id = ""
mb_engine_id = ""
bucket_name = ""
staging_bucket = ""
bq_dataset = "telcom_demo"

if deploy_meta_path.exists():
    try:
        d = json.loads(deploy_meta_path.read_text())
        rt = d.get("remote_agent_runtime_id", "")
        m = re.match(r"^projects/([^/]+)/locations/([^/]+)/reasoningEngines/([^/]+)$", rt)
        if m:
            project_id, region, engine_id = m.group(1), m.group(2), m.group(3)
        if d.get("memory_bank_engine_id"):
            mb_engine_id = str(d["memory_bank_engine_id"]).split("/")[-1]
    except Exception:
        pass

if mb_meta_path.exists():
    try:
        m_data = json.loads(mb_meta_path.read_text())
        if not mb_engine_id and m_data.get("memory_bank_engine_id"):
            mb_engine_id = str(m_data["memory_bank_engine_id"]).split("/")[-1]
        mb_res = m_data.get("memory_bank_resource_name", "")
        m = re.match(r"^projects/([^/]+)/locations/([^/]+)/reasoningEngines/([^/]+)$", mb_res)
        if m:
            if not project_id:
                project_id = m.group(1)
            if not region:
                region = m.group(2)
            if not mb_engine_id:
                mb_engine_id = m.group(3)
    except Exception:
        pass

if cfg_path.exists():
    cfg_text = cfg_path.read_text()
    def get_cfg(var_name):
        m = re.search(rf'{var_name}\s*=\s*os\.getenv\(\s*["\x27]{var_name}["\x27]\s*,\s*f?["\x27]([^"\x27]+)["\x27]\s*\)', cfg_text)
        return m.group(1) if m and m.group(1) != "xxx" else ""

    cfg_proj = get_cfg("GCP_PROJECT_ID")
    if cfg_proj:
        project_id = cfg_proj
    cfg_loc = get_cfg("GCP_LOCATION")
    if cfg_loc:
        region = cfg_loc
    bucket_name = get_cfg("BUCKET_NAME").removeprefix("gs://")
    staging_bucket = get_cfg("STAGING_BUCKET").removeprefix("gs://")
    cfg_ds = get_cfg("BQ_DATASET_ID")
    if cfg_ds:
        bq_dataset = cfg_ds
    else:
        bq_table = get_cfg("BQ_TELEMETRY_TABLE_ID") or get_cfg("BQ_TABLE_ID")
        if bq_table and "." in bq_table and "{" not in bq_table:
            parts = bq_table.split(".")
            if len(parts) == 3:
                bq_dataset = parts[1]

print(f'PROJECT_ID="{project_id}"')
print(f'REGION="{region}"')
print(f'ENGINE_ID="{engine_id}"')
print(f'MB_ENGINE_ID="{mb_engine_id}"')
print(f'BUCKET_NAME="{bucket_name}"')
print(f'STAGING_BUCKET="{staging_bucket}"')
print(f'BQ_DATASET="{bq_dataset}"')
PYEOF
)"

if [[ -z "${PROJECT_ID}" ]]; then
  echo "Error: Could not resolve GCP_PROJECT_ID from metadata or config.py." >&2
  exit 1
fi

# Resolve project ID if numeric project number was in metadata
if [[ "${PROJECT_ID}" =~ ^[0-9]+$ ]]; then
  PROJECT_ID="$(gcloud projects describe "${PROJECT_ID}" --format="value(projectId)")"
fi

echo "=============================================================================="
echo " Full Teardown Summary"
echo "   Project ID          : ${PROJECT_ID}"
echo "   Region              : ${REGION}"
echo "   Agent Engine ID     : ${ENGINE_ID:-<none>}"
echo "   Memory Bank ID      : ${MB_ENGINE_ID:-<none>}"
echo "   BigQuery Dataset    : ${PROJECT_ID}:${BQ_DATASET}"
echo "   Artifact GCS Bucket : ${BUCKET_NAME:+gs://${BUCKET_NAME}}"
echo "   Staging GCS Bucket  : ${STAGING_BUCKET:+gs://${STAGING_BUCKET}}"
echo "=============================================================================="

TOKEN="$(gcloud auth print-access-token)"

# ------------------------------------------------------------------------------
# 0. Optional: Teardown Model Armor & Agent Gateway if configured
# ------------------------------------------------------------------------------
GATEWAY_NAME="${GATEWAY_NAME:-agent-gateway-v0}"
if curl -sf -H "Authorization: Bearer ${TOKEN}" \
  "https://networkservices.googleapis.com/v1/projects/${PROJECT_ID}/locations/${REGION}/agentGateways/${GATEWAY_NAME}" >/dev/null 2>&1; then
  echo ""
  echo "=== [0/4] Detected Agent Gateway '${GATEWAY_NAME}' — running Model Armor cleanup ==="
  bash "${SCRIPT_DIR}/Model_Armor_set_up/cleanup_model_armor.sh" || true
  TOKEN="$(gcloud auth print-access-token)"
fi

# ------------------------------------------------------------------------------
# 1. Delete Deployed Agent Reasoning Engine
# ------------------------------------------------------------------------------
if [[ -n "${ENGINE_ID}" ]]; then
  echo ""
  echo "=== [1/4] Deleting Deployed Agent Reasoning Engine (${ENGINE_ID}) ==="
  curl -s -X DELETE \
    -H "Authorization: Bearer ${TOKEN}" \
    -H "Content-Type: application/json" \
    "https://${REGION}-aiplatform.googleapis.com/v1beta1/projects/${PROJECT_ID}/locations/${REGION}/reasoningEngines/${ENGINE_ID}?force=true" || true
  echo ""
  rm -f "${DEPLOY_META}"
  echo "Deleted Agent Reasoning Engine ${ENGINE_ID} and removed ${DEPLOY_META}."
else
  echo ""
  echo "=== [1/4] No Deployed Agent Reasoning Engine ID found; skipping. ==="
fi

# ------------------------------------------------------------------------------
# 2. Delete Memory Bank Reasoning Engine
# ------------------------------------------------------------------------------
if [[ -n "${MB_ENGINE_ID}" ]]; then
  echo ""
  echo "=== [2/4] Deleting Memory Bank Reasoning Engine (${MB_ENGINE_ID}) ==="
  curl -s -X DELETE \
    -H "Authorization: Bearer ${TOKEN}" \
    -H "Content-Type: application/json" \
    "https://${REGION}-aiplatform.googleapis.com/v1beta1/projects/${PROJECT_ID}/locations/${REGION}/reasoningEngines/${MB_ENGINE_ID}?force=true" || true
  echo ""
  rm -f "${MB_META}"
  echo "Deleted Memory Bank Reasoning Engine ${MB_ENGINE_ID} and removed ${MB_META}."
else
  echo ""
  echo "=== [2/4] No Memory Bank Reasoning Engine ID found; skipping. ==="
fi

# ------------------------------------------------------------------------------
# 3. Delete BigQuery Dataset (and all tables inside it)
# ------------------------------------------------------------------------------
if [[ -n "${BQ_DATASET}" ]]; then
  echo ""
  echo "=== [3/4] Deleting BigQuery Dataset '${PROJECT_ID}:${BQ_DATASET}' ==="
  HTTP_CODE=$(curl -s -o /dev/null -w "%{http_code}" -X DELETE \
    -H "Authorization: Bearer ${TOKEN}" \
    -H "X-Goog-User-Project: ${PROJECT_ID}" \
    "https://bigquery.googleapis.com/bigquery/v2/projects/${PROJECT_ID}/datasets/${BQ_DATASET}?deleteContents=true")
  if [[ "${HTTP_CODE}" == "204" || "${HTTP_CODE}" == "200" ]]; then
    echo "Deleted BigQuery dataset ${PROJECT_ID}:${BQ_DATASET} (and all tables inside it)."
  elif [[ "${HTTP_CODE}" == "404" ]]; then
    echo "BigQuery dataset ${PROJECT_ID}:${BQ_DATASET} does not exist; skipping."
  else
    echo "Warning: BigQuery dataset delete returned HTTP ${HTTP_CODE}."
  fi
fi

# ------------------------------------------------------------------------------
# 4. Delete GCS Buckets (Artifact & Staging)
# ------------------------------------------------------------------------------
echo ""
echo "=== [4/4] Deleting GCS Buckets ==="
for BKT in "${BUCKET_NAME}" "${STAGING_BUCKET}"; do
  if [[ -n "${BKT}" ]]; then
    if gcloud storage buckets describe "gs://${BKT}" --project="${PROJECT_ID}" >/dev/null 2>&1; then
      echo "Deleting bucket gs://${BKT} and all its objects..."
      gcloud storage rm --recursive "gs://${BKT}" --project="${PROJECT_ID}" --quiet
      echo "Deleted gs://${BKT}."
    else
      echo "Bucket gs://${BKT} does not exist; skipping."
    fi
  fi
done

echo ""
echo "=============================================================================="
echo " Teardown Complete! All Agent Engines, Memory Bank, BigQuery Dataset, and"
echo " GCS Buckets have been deleted."
echo "=============================================================================="
