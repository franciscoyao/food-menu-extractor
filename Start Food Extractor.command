#!/usr/bin/env bash
# Food Menu Extractor — macOS double-click launcher
cd "$(dirname "$0")"
if command -v python3 &>/dev/null; then PY=python3
elif command -v python &>/dev/null; then PY=python
else
    osascript -e 'display alert "Python not found" message "Install Python 3.9+ from python.org and run setup.sh first."'
    exit 1
fi
$PY app.py
