#!/usr/bin/env bash
# Food Menu Extractor — macOS double-click launcher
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
    osascript -e 'display alert "Setup needed" message "Run setup.sh first to install dependencies."'
    exit 1
fi
$PY app.py
