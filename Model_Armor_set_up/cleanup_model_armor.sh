#!/usr/bin/env bash
# ==============================================================================
# Teardown & Cleanup Script for Agent Gateway & Model Armor
# Unbinds the Gateway from the deployed Reasoning Engine, then deletes the
# AuthzPolicy, AuthzExtension, Agent Gateway, and Model Armor Templates.
# Automatically reads project, region, and Engine ID from deployment_metadata.json.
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

if [[ "${META_PROJECT}" =~ ^[0-9]+$ ]]; then
  PROJECT_NUMBER="${META_PROJECT}"
else
  PROJECT_NUMBER="$(gcloud projects describe "${PROJECT_ID}" --format="value(projectNumber)")"
fi

GATEWAY_NAME="${GATEWAY_NAME:-agent-gateway-v0}"
INPUT_TEMPLATE="${INPUT_TEMPLATE:-temcom_agent_input_template}"
OUTPUT_TEMPLATE="${OUTPUT_TEMPLATE:-temcom_agent_output_template}"

export CLOUDSDK_API_ENDPOINT_OVERRIDES_MODELARMOR="https://modelarmor.${REGION}.rep.googleapis.com/"

echo "=============================================================================="
echo " Removing Agent Gateway & Model Armor Setup"
echo "   Project ID     : ${PROJECT_ID}"
echo "   Project Number : ${PROJECT_NUMBER}"
echo "   Region         : ${REGION}"
echo "   Engine ID      : ${ENGINE_ID}"
echo "   Gateway Name   : ${GATEWAY_NAME}"
echo "=============================================================================="

echo ""
echo "=== Step 1: Unbind Gateway from Reasoning Engine (${ENGINE_ID}) ==="
OP_RESPONSE=$(curl -s -X PATCH \
  -H "Authorization: Bearer $(gcloud auth print-access-token)" \
  -H "X-Goog-User-Project: ${PROJECT_ID}" \
  -H "Content-Type: application/json" \
  -d '{"spec": {"deploymentSpec": {"agentGatewayConfig": {}}}}' \
  "https://${REGION}-aiplatform.googleapis.com/v1/projects/${PROJECT_ID}/locations/${REGION}/reasoningEngines/${ENGINE_ID}?updateMask=spec.deploymentSpec.agentGatewayConfig")

OP_NAME=$(echo "${OP_RESPONSE}" | grep -o '"name": *"[^"]*operations/[^"]*"' | head -n1 | cut -d'"' -f4 || true)

if [[ -n "${OP_NAME}" ]]; then
  echo "Waiting for Reasoning Engine unbind operation (${OP_NAME}) to complete..."
  while true; do
    STATUS=$(curl -s \
      -H "Authorization: Bearer $(gcloud auth print-access-token)" \
      -H "X-Goog-User-Project: ${PROJECT_ID}" \
      "https://${REGION}-aiplatform.googleapis.com/v1/${OP_NAME}")
    if echo "${STATUS}" | grep -q '"done": true'; then
      echo "Reasoning Engine unbind complete!"
      break
    fi
    echo "Still updating Reasoning Engine... waiting 10s"
    sleep 10
  done
else
  echo "No active operation returned (Reasoning Engine may already be unbound)."
fi

echo ""
echo "=== Step 2: Delete AuthzPolicy (${GATEWAY_NAME}-aisecurity-authzpolicy) ==="
gcloud network-security authz-policies delete "${GATEWAY_NAME}-aisecurity-authzpolicy" \
  --location="${REGION}" \
  --project="${PROJECT_ID}" \
  --quiet || echo "AuthzPolicy already deleted or not found."

echo ""
echo "=== Step 3: Delete AuthzExtension (${GATEWAY_NAME}-aisecurity-authzextension) ==="
gcloud service-extensions authz-extensions delete "${GATEWAY_NAME}-aisecurity-authzextension" \
  --location="${REGION}" \
  --project="${PROJECT_ID}" \
  --quiet || echo "AuthzExtension already deleted or not found."

echo ""
echo "=== Step 4: Delete Agent Gateway (${GATEWAY_NAME}) ==="
curl -s -X DELETE \
  -H "Authorization: Bearer $(gcloud auth print-access-token)" \
  -H "X-Goog-User-Project: ${PROJECT_ID}" \
  "https://networkservices.googleapis.com/v1/projects/${PROJECT_ID}/locations/${REGION}/agentGateways/${GATEWAY_NAME}"
echo ""

echo "=== Step 5: Delete Model Armor Templates (${INPUT_TEMPLATE}, ${OUTPUT_TEMPLATE}) ==="
gcloud model-armor templates delete "${INPUT_TEMPLATE}" \
  --location="${REGION}" \
  --project="${PROJECT_ID}" \
  --quiet || echo "${INPUT_TEMPLATE} already deleted or not found."

gcloud model-armor templates delete "${OUTPUT_TEMPLATE}" \
  --location="${REGION}" \
  --project="${PROJECT_ID}" \
  --quiet || echo "${OUTPUT_TEMPLATE} already deleted or not found."

echo ""
echo "=== Cleanup Complete! ==="
