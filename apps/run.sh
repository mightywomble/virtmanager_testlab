#!/bin/bash

# K8s Terraform Lab Wizard Launcher
# This script activates the virtual environment and runs the app

set -e

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
VENV_PATH="$SCRIPT_DIR/.venv"
PYTHON="$VENV_PATH/bin/python3"

# Check if venv exists
if [ ! -d "$VENV_PATH" ]; then
    echo "Virtual environment not found at $VENV_PATH"
    echo "Creating virtual environment..."
    python3 -m venv "$VENV_PATH"
    echo "Installing dependencies..."
    "$PYTHON" -m pip install --upgrade pip
    "$PYTHON" -m pip install -r "$SCRIPT_DIR/requirements.txt"
fi

# Run the app
export PYTHONPATH="$SCRIPT_DIR:$PYTHONPATH"
exec "$PYTHON" -c "from lab_wizard.app import main; exit(main())"
