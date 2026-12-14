#!/usr/bin/env python3
"""
CLI Entrypoint for the Uber Eats Full Menu & Structure Extractor.

For the interactive Web Dashboard, run:
    python3 app.py
or pass --ui here:
    python3 uber_eats_menu_scraper.py --ui
"""

from __future__ import annotations

from ubereats_extractor.cli import load_from_json_file, main
from ubereats_extractor.exporter import export_dataset, safe_stem, write_csv_bundle, write_xlsx
from ubereats_extractor.parser import (
    assemble_full_dataset,
    build_category_summary,
    build_structure_rows,
    extract_menu_from_store_payload,
    extract_store_info,
    parse_customizations,
    parse_price,
)

__all__ = [
    "assemble_full_dataset",
    "build_category_summary",
    "build_structure_rows",
    "export_dataset",
    "extract_menu_from_store_payload",
    "extract_store_info",
    "load_from_json_file",
    "main",
    "parse_customizations",
    "parse_price",
    "safe_stem",
    "write_csv_bundle",
    "write_xlsx",
]

if __name__ == "__main__":
    main()
