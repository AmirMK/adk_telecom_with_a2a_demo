#!/usr/bin/env bash
# ==============================================================================
# Step 3: Grant Reasoning Engine Service Agent IAM Roles & Associate Gateway
# Reads project, project number, region, and Reasoning Engine ID from
# telcom_demo_a2a/deployment_metadata.json.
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

echo "=============================================================================="
echo " [Step 3/4] Granting IAM Roles & Associating Reasoning Engine with Gateway"
echo "   Project ID     : ${PROJECT_ID}"
echo "   Project Number : ${PROJECT_NUMBER}"
echo "   Region         : ${REGION}"
echo "   Engine ID      : ${ENGINE_ID}"
echo "   Gateway Name   : ${GATEWAY_NAME}"
echo "=============================================================================="

echo ""
echo "-> [3A] Granting Model Armor IAM roles to Reasoning Engine Service Agent..."
RE_SERVICE_AGENT="serviceAccount:service-${PROJECT_NUMBER}@gcp-sa-aiplatform-re.iam.gserviceaccount.com"

gcloud projects add-iam-policy-binding "${PROJECT_ID}" \
  --member="${RE_SERVICE_AGENT}" \
  --role="roles/modelarmor.calloutUser" \
  --condition=None \
  --quiet >/dev/null

gcloud projects add-iam-policy-binding "${PROJECT_ID}" \
  --member="${RE_SERVICE_AGENT}" \
  --role="roles/modelarmor.user" \
  --condition=None \
  --quiet >/dev/null

echo "   Granted roles/modelarmor.calloutUser and roles/modelarmor.user to ${RE_SERVICE_AGENT}."

echo ""
echo "-> [3B] Associating Reasoning Engine (${ENGINE_ID}) with Gateway (${GATEWAY_NAME})..."
OP_RESPONSE=$(curl -s -X PATCH \
  -H "Authorization: Bearer $(gcloud auth print-access-token)" \
  -H "Content-Type: application/json" \
  -d "{
    \"spec\": {
      \"deploymentSpec\": {
        \"agentGatewayConfig\": {
          \"clientToAgentConfig\": {
            \"agentGateway\": \"projects/${PROJECT_ID}/locations/${REGION}/agentGateways/${GATEWAY_NAME}\"
          }
        }
      }
    }
  }" \
  "https://${REGION}-aiplatform.googleapis.com/v1/projects/${PROJECT_ID}/locations/${REGION}/reasoningEngines/${ENGINE_ID}?updateMask=spec.deploymentSpec.agentGatewayConfig")

echo "${OP_RESPONSE}"

OP_NAME=$(echo "${OP_RESPONSE}" | grep -o '"name": *"[^"]*operations/[^"]*"' | head -n1 | cut -d'"' -f4 || true)

if [[ -n "${OP_NAME}" ]]; then
  echo "Waiting for Reasoning Engine bind operation (${OP_NAME}) to complete..."
  while true; do
    STATUS=$(curl -s \
      -H "Authorization: Bearer $(gcloud auth print-access-token)" \
      "https://${REGION}-aiplatform.googleapis.com/v1/${OP_NAME}")
    if echo "${STATUS}" | grep -q '"done": true'; then
      echo "Reasoning Engine (${ENGINE_ID}) is now bound to ${GATEWAY_NAME} and ACTIVE!"
      break
    fi
    echo "Still updating Reasoning Engine... waiting 10s"
    sleep 10
  done
fi

echo ""
echo "Step 3 complete: Reasoning Engine '${ENGINE_ID}' is associated with '${GATEWAY_NAME}'."
