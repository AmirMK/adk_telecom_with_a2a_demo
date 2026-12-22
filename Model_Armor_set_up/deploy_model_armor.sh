#!/usr/bin/env bash
# ==============================================================================
# All-in-One Model Armor Deployment & Verification Runner
# Sequentially executes:
#   1. 1_create_templates.sh  (Creates Input & Output Model Armor templates)
#   2. 2_setup_gateway.sh     (Creates Client-to-Agent Gateway, AuthzExtension & AuthzPolicy)
#   3. 3_associate_gateway.sh (Grants IAM roles & binds Gateway to deployed Reasoning Engine)
#   4. 4_test_model_armor.sh  (Verifies HTTP 403 block on prompt-injection test)
# ==============================================================================

set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
ROOT_DIR="$(cd "${SCRIPT_DIR}/.." && pwd)"
METADATA_FILE="${ROOT_DIR}/telcom_demo_a2a/deployment_metadata.json"

if [[ ! -f "${METADATA_FILE}" ]]; then
  echo "Error: Deployment metadata not found at ${METADATA_FILE}." >&2
  echo "Please deploy the agent first by running: python deploy.py" >&2
  exit 1
fi

bash "${SCRIPT_DIR}/1_create_templates.sh"
echo ""
bash "${SCRIPT_DIR}/2_setup_gateway.sh"
echo ""
bash "${SCRIPT_DIR}/3_associate_gateway.sh"
echo ""
bash "${SCRIPT_DIR}/4_test_model_armor.sh"

echo ""
echo "=============================================================================="
echo " Model Armor Setup & Verification Complete!"
echo "=============================================================================="
