#!/usr/bin/env bash
# ==============================================================================
# Creates a local Python virtual environment (.venv), installs all required
# packages matching Vertex AI Agent Engine, and activates .venv automatically.
#
# Usage:
#   source ./setup_venv.sh
# ==============================================================================

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
VENV_DIR="${SCRIPT_DIR}/.venv"
REQ_FILE="${SCRIPT_DIR}/requirements.txt"

echo "=============================================================================="
echo " Creating Python Virtual Environment at: ${VENV_DIR}"
echo "=============================================================================="

# Prefer Python 3.12 (matches Vertex AI Agent Engine runtime) if available
PYTHON_BIN=""
for candidate in python3.12 /usr/local/bin/python3.12 /opt/homebrew/bin/python3.12 python3; do
  if command -v "${candidate}" >/dev/null 2>&1; then
    PYTHON_BIN="$(command -v "${candidate}")"
    break
  fi
done

if [[ -z "${PYTHON_BIN}" ]]; then
  echo "Error: Python 3 is not installed or not in PATH." >&2
  return 1 2>/dev/null || exit 1
fi

echo "Using Python interpreter: ${PYTHON_BIN} ($(${PYTHON_BIN} --version))"

# Create .venv and install dependencies
if command -v uv >/dev/null 2>&1 || [[ -x "${HOME}/.local/bin/uv" ]]; then
  UV_BIN="$(command -v uv || echo "${HOME}/.local/bin/uv")"
  echo "Using uv (${UV_BIN}) for fast environment creation..."
  "${UV_BIN}" venv --python "${PYTHON_BIN}" "${VENV_DIR}"
  "${UV_BIN}" pip install \
    --python "${VENV_DIR}/bin/python" \
    --default-index https://pypi.org/simple \
    -r "${REQ_FILE}"
else
  "${PYTHON_BIN}" -m venv "${VENV_DIR}"
  "${VENV_DIR}/bin/pip" install --upgrade pip
  "${VENV_DIR}/bin/pip" install \
    --index-url https://pypi.org/simple \
    -r "${REQ_FILE}"
fi

# Activate the virtual environment
# shellcheck disable=SC1091
source "${VENV_DIR}/bin/activate"

echo ""
echo "=============================================================================="
echo " Virtual environment created and activated: $(which python)"
echo "=============================================================================="
