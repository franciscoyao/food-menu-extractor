#!/usr/bin/env python3
"""One-command launcher for the Food Menu Extractor Web Dashboard.

Supports Uber Eats, Bolt Food, and Glovo restaurant URLs.
"""

from __future__ import annotations

import argparse

from ubereats_extractor.web_ui import run_web_ui


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Launch the Food Menu Extractor Web Dashboard (Uber Eats, Bolt Food, Glovo)."
    )
    parser.add_argument("--host", default="127.0.0.1", help="Bind host (default: 127.0.0.1)")
    parser.add_argument("--port", type=int, default=8765, help="Port (default: 8765)")
    parser.add_argument("--no-browser", action="store_true", help="Do not auto-open browser tab")
    args = parser.parse_args()
    run_web_ui(host=args.host, port=args.port, open_browser=not args.no_browser)


if __name__ == "__main__":
    main()
