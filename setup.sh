#!/usr/bin/env bash
# Food Menu Extractor — first-time setup (Linux / macOS)
# Run once:  bash setup.sh
set -e
cd "$(dirname "$0")"

if command -v python3 &>/dev/null; then PY=python3
elif command -v python &>/dev/null; then PY=python
else echo "ERROR: Python 3.9+ required. Install from https://www.python.org/"; exit 1; fi

echo "=== Food Menu Extractor Setup ==="
echo "Python: $($PY --version)"
echo ""

echo "--- Installing Python dependencies ---"
$PY -m pip install --upgrade pip
$PY -m pip install -r requirements.txt

echo ""
echo "--- Installing Playwright browsers ---"
$PY -m playwright install chromium

echo ""
echo "=== Setup complete! ==="
echo "Run:  bash start.sh"
