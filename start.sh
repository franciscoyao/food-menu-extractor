#!/usr/bin/env bash
# Food Menu Extractor — Linux / macOS launcher
# Run:  bash start.sh
set -e
cd "$(dirname "$0")"

# Find python3 or python
if command -v python3 &>/dev/null; then
    PY=python3
elif command -v python &>/dev/null; then
    PY=python
else
    echo "ERROR: Python not found. Install Python 3.9+ from https://www.python.org/"
    exit 1
fi

echo "Using $($PY --version)"
$PY app.py "$@"
