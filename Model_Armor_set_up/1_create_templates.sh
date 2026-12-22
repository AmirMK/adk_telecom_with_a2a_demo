#!/usr/bin/env bash
# ==============================================================================
# Step 1: Create Model Armor Input & Output Templates
# Reads project and region automatically from telcom_demo_a2a/deployment_metadata.json
# and telcom_demo_a2a/config.py.
# ==============================================================================

set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
ROOT_DIR="$(cd "${SCRIPT_DIR}/.." && pwd)"
METADATA_FILE="${ROOT_DIR}/telcom_demo_a2a/deployment_metadata.json"
CONFIG_FILE="${ROOT_DIR}/telcom_demo_a2a/config.py"

if [[ ! -f "${METADATA_FILE}" ]]; then
  echo "Error: Deployment metadata not found at ${METADATA_FILE}." >&2
  echo "Please deploy the agent first by running: python deploy.py" >&2
  exit 1
fi

eval "$(python3 - "${METADATA_FILE}" "${CONFIG_FILE}" <<'PYEOF'
import json, re, sys
from pathlib import Path

meta = json.loads(Path(sys.argv[1]).read_text())
runtime_id = meta.get("remote_agent_runtime_id", "")
m = re.match(r"^projects/([^/]+)/locations/([^/]+)/reasoningEngines/([^/]+)$", runtime_id)
if not m:
    sys.stderr.write(f"Error: Invalid remote_agent_runtime_id in {sys.argv[1]}. Please deploy the agent first.\n")
    sys.exit(1)

proj_from_meta, region, engine_id = m.group(1), m.group(2), m.group(3)
project_id = ""
cfg_path = Path(sys.argv[2])
if cfg_path.exists():
    cfg_text = cfg_path.read_text()
    pm = re.search(r'GCP_PROJECT_ID\s*=\s*os\.getenv\(\s*["\x27]GCP_PROJECT_ID["\x27]\s*,\s*["\x27]([^"\x27]+)["\x27]\s*\)', cfg_text)
    if pm and pm.group(1) != "xxx":
        project_id = pm.group(1)

print(f'META_PROJECT="{proj_from_meta}"')
print(f'PROJECT_ID="{project_id}"')
print(f'REGION="{region}"')
print(f'ENGINE_ID="{engine_id}"')
PYEOF
)"

if [[ -z "${PROJECT_ID}" ]]; then
  PROJECT_ID="$(gcloud projects describe "${META_PROJECT}" --format="value(projectId)")"
fi

INPUT_TEMPLATE_ID="${INPUT_TEMPLATE_ID:-temcom_agent_input_template}"
OUTPUT_TEMPLATE_ID="${OUTPUT_TEMPLATE_ID:-temcom_agent_output_template}"

# Model Armor requires its regional endpoint override for gcloud commands
export CLOUDSDK_API_ENDPOINT_OVERRIDES_MODELARMOR="https://modelarmor.${REGION}.rep.googleapis.com/"

echo "=============================================================================="
echo " [Step 1/4] Creating Model Armor Templates"
echo "   Project ID : ${PROJECT_ID}"
echo "   Region     : ${REGION}"
echo "   Engine ID  : ${ENGINE_ID}"
echo "=============================================================================="

echo "Enabling required APIs (modelarmor, dlp, networkservices, networksecurity, agentregistry)..."
gcloud services enable \
  modelarmor.googleapis.com \
  dlp.googleapis.com \
  networkservices.googleapis.com \
  networksecurity.googleapis.com \
  agentregistry.googleapis.com \
  --project="${PROJECT_ID}"

echo ""
echo "-> Creating Input Template (${INPUT_TEMPLATE_ID})..."
if gcloud model-armor templates describe "${INPUT_TEMPLATE_ID}" --location="${REGION}" --project="${PROJECT_ID}" >/dev/null 2>&1; then
  echo "   Template ${INPUT_TEMPLATE_ID} already exists. Updating..."
  gcloud model-armor templates update "${INPUT_TEMPLATE_ID}" \
    --project="${PROJECT_ID}" \
    --location="${REGION}" \
    --malicious-uri-filter-settings-enforcement=enabled \
    --pi-and-jailbreak-filter-settings-enforcement=enabled \
    --pi-and-jailbreak-filter-settings-confidence-level=medium-and-above \
    --basic-config-filter-enforcement=disabled \
    --template-metadata-log-sanitize-operations
else
  gcloud model-armor templates create "${INPUT_TEMPLATE_ID}" \
    --project="${PROJECT_ID}" \
    --location="${REGION}" \
    --malicious-uri-filter-settings-enforcement=enabled \
    --pi-and-jailbreak-filter-settings-enforcement=enabled \
    --pi-and-jailbreak-filter-settings-confidence-level=medium-and-above \
    --basic-config-filter-enforcement=disabled \
    --template-metadata-log-sanitize-operations
fi

echo ""
echo "-> Creating Output Template (${OUTPUT_TEMPLATE_ID})..."
if gcloud model-armor templates describe "${OUTPUT_TEMPLATE_ID}" --location="${REGION}" --project="${PROJECT_ID}" >/dev/null 2>&1; then
  echo "   Template ${OUTPUT_TEMPLATE_ID} already exists. Updating..."
  gcloud model-armor templates update "${OUTPUT_TEMPLATE_ID}" \
    --project="${PROJECT_ID}" \
    --location="${REGION}" \
    --malicious-uri-filter-settings-enforcement=enabled \
    --pi-and-jailbreak-filter-settings-enforcement=enabled \
    --pi-and-jailbreak-filter-settings-confidence-level=medium-and-above \
    --basic-config-filter-enforcement=enabled \
    --rai-settings-filters='[
      {"filterType": "HATE_SPEECH", "confidenceLevel": "HIGH"},
      {"filterType": "DANGEROUS", "confidenceLevel": "HIGH"},
      {"filterType": "SEXUALLY_EXPLICIT", "confidenceLevel": "HIGH"},
      {"filterType": "HARASSMENT", "confidenceLevel": "HIGH"}
    ]' \
    --template-metadata-log-sanitize-operations
else
  gcloud model-armor templates create "${OUTPUT_TEMPLATE_ID}" \
    --project="${PROJECT_ID}" \
    --location="${REGION}" \
    --malicious-uri-filter-settings-enforcement=enabled \
    --pi-and-jailbreak-filter-settings-enforcement=enabled \
    --pi-and-jailbreak-filter-settings-confidence-level=medium-and-above \
    --basic-config-filter-enforcement=enabled \
    --rai-settings-filters='[
      {"filterType": "HATE_SPEECH", "confidenceLevel": "HIGH"},
      {"filterType": "DANGEROUS", "confidenceLevel": "HIGH"},
      {"filterType": "SEXUALLY_EXPLICIT", "confidenceLevel": "HIGH"},
      {"filterType": "HARASSMENT", "confidenceLevel": "HIGH"}
    ]' \
    --template-metadata-log-sanitize-operations
fi

echo ""
echo "Step 1 complete: Model Armor templates '${INPUT_TEMPLATE_ID}' and '${OUTPUT_TEMPLATE_ID}' are ready."
