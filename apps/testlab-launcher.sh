#!/usr/bin/env bash

set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO_ROOT="$(cd "${SCRIPT_DIR}/.." && pwd)"
VENV_DIR="${SCRIPT_DIR}/.venv"
PYTHON_BIN="${VENV_DIR}/bin/python"
PIP_BIN="${VENV_DIR}/bin/pip"

notify_error() {
  local message="$1"
  if command -v notify-send >/dev/null 2>&1; then
    notify-send "TestLab" "${message}"
  elif command -v zenity >/dev/null 2>&1; then
    zenity --error --title="TestLab" --text="${message}"
  fi
}

ensure_venv() {
  if [[ -x "${PYTHON_BIN}" ]]; then
    return
  fi

  python3 -m venv "${VENV_DIR}" || {
    notify_error "Failed to create the TestLab virtual environment."
    exit 1
  }

  "${PIP_BIN}" install --upgrade pip >/dev/null || {
    notify_error "Failed to upgrade pip for TestLab."
    exit 1
  }

  "${PIP_BIN}" install -r "${SCRIPT_DIR}/requirements.txt" >/dev/null || {
    notify_error "Failed to install TestLab dependencies."
    exit 1
  }
}

ensure_venv

cd "${REPO_ROOT}"
exec "${PYTHON_BIN}" "${SCRIPT_DIR}/run_lab_wizard.py"
