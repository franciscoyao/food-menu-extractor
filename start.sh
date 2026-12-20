#!/usr/bin/env bash
# Food Menu Extractor — Linux / macOS launcher
# Run:  bash start.sh
set -e
cd "$(dirname "$0")"

# Prefer the Python that has playwright installed
FRAMEWORK_PY="/Library/Frameworks/Python.framework/Versions/3.14/bin/python3"
if [ -x "$FRAMEWORK_PY" ] && "$FRAMEWORK_PY" -c "import playwright" 2>/dev/null; then
    PY="$FRAMEWORK_PY"
elif command -v python3 &>/dev/null && python3 -c "import playwright" 2>/dev/null; then
    PY=python3
elif command -v python &>/dev/null && python -c "import playwright" 2>/dev/null; then
    PY=python
else
    echo "ERROR: Playwright not found. Run: bash setup.sh"
    exit 1
fi

echo "Using $($PY --version)"
$PY app.py "$@"
