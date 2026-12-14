"""Excel (.xlsx), CSV, ZIP, TSV, and JSON exporters for Uber Eats menu datasets."""

from __future__ import annotations

import csv
import io
import json
import re
import zipfile
from pathlib import Path
from typing import Any

from .models import (
    CATEGORY_COLUMNS,
    INFO_COLUMNS,
    MENU_COLUMNS,
    SIDE_COLUMNS,
    STRUCTURE_COLUMNS,
)
from .parser import price_float


def safe_stem(text: str, fallback: str = "ubereats_menu") -> str:
    text = (text or fallback).strip().lower()
    text = re.sub(r"[^\w\s-]", "", text)
    text = re.sub(r"\s+", "_", text)
    return text[:60] or fallback


def _csv_string(rows: list[dict[str, Any]], columns: list[str]) -> str:
    buf = io.StringIO()
    writer = csv.DictWriter(buf, fieldnames=columns, extrasaction="ignore")
    writer.writeheader()
    writer.writerows(rows)
    return "\ufeff" + buf.getvalue()


def _write_csv_table(rows: list[dict[str, Any]], columns: list[str], path: Path) -> None:
    path.write_text(_csv_string(rows, columns), encoding="utf-8")


def build_tsv(rows: list[dict[str, Any]], columns: list[str]) -> str:
    """Build tab-separated text ready for direct paste into Excel / Google Sheets."""
    buf = io.StringIO()
    writer = csv.DictWriter(buf, fieldnames=columns, delimiter="\t", extrasaction="ignore")
    writer.writeheader()
    cleaned_rows = [
        {k: str(r.get(k, "")).replace("\t", " ").replace("\n", " ") for k in columns}
        for r in rows
    ]
    writer.writerows(cleaned_rows)
    return buf.getvalue()


def build_csv_files_map(
    dataset: dict[str, Any],
    stem: str,
    include_extra_csvs: bool = True,
) -> dict[str, str]:
    """Return {filename: csv_content} for all generated CSV tables."""
    files: dict[str, str] = {
        f"{stem}.csv": _csv_string(dataset.get("menu_rows", []), MENU_COLUMNS),
    }
    if not include_extra_csvs:
        return files

    if dataset.get("side_rows"):
        files[f"{stem}_sides.csv"] = _csv_string(dataset["side_rows"], SIDE_COLUMNS)
    if dataset.get("structure_rows"):
        files[f"{stem}_structure.csv"] = _csv_string(dataset["structure_rows"], STRUCTURE_COLUMNS)
    if dataset.get("category_rows"):
        files[f"{stem}_categories.csv"] = _csv_string(dataset["category_rows"], CATEGORY_COLUMNS)

    info_rows = [{"Field": k, "Value": v} for k, v in (dataset.get("store_info") or {}).items()]
    if info_rows:
        files[f"{stem}_restaurant.csv"] = _csv_string(info_rows, INFO_COLUMNS)
    return files


def write_csv_bundle(
    dataset: dict[str, Any],
    outdir: Path,
    stem: str,
    include_extra_csvs: bool = True,
) -> list[Path]:
    written: list[Path] = []
    for filename, content in build_csv_files_map(dataset, stem, include_extra_csvs).items():
        path = outdir / filename
        path.write_text(content, encoding="utf-8")
        written.append(path)
    return written


def build_zip_bytes(dataset: dict[str, Any], stem: str) -> bytes:
    """Create an in-memory ZIP containing all CSV tables + Excel workbook (if available)."""
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        for filename, content in build_csv_files_map(dataset, stem, include_extra_csvs=True).items():
            zf.writestr(filename, content.encode("utf-8"))
        xlsx_bytes = build_xlsx_bytes(dataset)
        if xlsx_bytes:
            zf.writestr(f"{stem}.xlsx", xlsx_bytes)
    return buf.getvalue()


def write_zip_bundle(dataset: dict[str, Any], path: Path, stem: str) -> Path:
    path.write_bytes(build_zip_bytes(dataset, stem))
    return path


def _populate_sheet(
    ws,
    columns: list[str],
    rows: list[dict[str, Any]],
    widths: dict[str, int],
    wrap_cols: set[str] | None = None,
    numeric_cols: set[str] | None = None,
    int_cols: set[str] | None = None,
    header_color: str = "162336",
) -> None:
    from openpyxl.styles import Alignment, Border, Font, PatternFill, Side

    ws.append(columns)
    header_font = Font(bold=True, color="FFFFFF", size=10)
    header_fill = PatternFill("solid", fgColor=header_color)
    zebra_fill = PatternFill("solid", fgColor="F7F9FC")
    thin_border = Border(bottom=Side(style="thin", color="E2E8F0"))

    for col_idx in range(1, len(columns) + 1):
        cell = ws.cell(row=1, column=col_idx)
        cell.font = header_font
        cell.fill = header_fill
        cell.alignment = Alignment(vertical="center", horizontal="left")
    ws.row_dimensions[1].height = 24

    numeric_cols = numeric_cols or set()
    int_cols = int_cols or set()
    wrap_cols = wrap_cols or set()

    for r_idx, row in enumerate(rows, start=2):
        values: list[Any] = []
        for col in columns:
            raw = row.get(col, "")
            if col in numeric_cols:
                num = price_float(raw)
                values.append(num if num is not None else raw)
            elif col in int_cols:
                try:
                    values.append(int(raw))
                except (TypeError, ValueError):
                    values.append(raw)
            else:
                values.append(raw)
        ws.append(values)

        is_zebra = r_idx % 2 == 1
        for c_idx, col_name in enumerate(columns, start=1):
            cell = ws.cell(row=r_idx, column=c_idx)
            cell.border = thin_border
            if is_zebra:
                cell.fill = zebra_fill
            if col_name in numeric_cols and isinstance(cell.value, (int, float)):
                cell.number_format = "#,##0.00"
            if col_name in wrap_cols:
                cell.alignment = Alignment(wrap_text=True, vertical="top")
            else:
                cell.alignment = Alignment(vertical="top")

    for col_idx, col_name in enumerate(columns, start=1):
        letter = ws.cell(row=1, column=col_idx).column_letter
        ws.column_dimensions[letter].width = widths.get(col_name, 20)

    ws.freeze_panes = "A2"
    if ws.max_row >= 1 and ws.max_column >= 1:
        ws.auto_filter.ref = ws.dimensions


def _build_workbook(dataset: dict[str, Any]):
    try:
        from openpyxl import Workbook
    except ImportError:
        return None

    wb = Workbook()

    # 1. Menu Items
    ws_menu = wb.active
    ws_menu.title = "Menu Items"
    _populate_sheet(
        ws_menu,
        MENU_COLUMNS,
        dataset.get("menu_rows", []),
        {
            "Restaurant": 24,
            "Menu": 18,
            "Category": 24,
            "Subsection": 20,
            "Item": 30,
            "Description": 46,
            "Price": 11,
            "Currency": 9,
            "Calories": 14,
            "Dietary / Tags": 20,
            "Badges": 16,
            "Available": 10,
            "Sold Out": 10,
            "Has Customizations": 17,
            "Modifier Groups Count": 18,
            "Sides & Customizations Summary": 62,
            "Item ID": 28,
            "Menu ID": 24,
            "Category ID": 24,
            "Subsection ID": 24,
            "Image URL": 38,
            "Item URL": 38,
        },
        wrap_cols={"Description", "Sides & Customizations Summary"},
        numeric_cols={"Price"},
        int_cols={"Modifier Groups Count"},
    )

    # 2. Sides & Customizations
    ws_sides = wb.create_sheet(title="Sides & Customizations")
    _populate_sheet(
        ws_sides,
        SIDE_COLUMNS,
        dataset.get("side_rows", []),
        {
            "Restaurant": 22,
            "Menu": 16,
            "Category": 22,
            "Item": 28,
            "Item Price": 11,
            "Currency": 9,
            "Modifier Group": 28,
            "Required": 10,
            "Min Selections": 14,
            "Max Selections": 14,
            "Option": 28,
            "Option Price": 12,
            "Default Qty": 11,
            "Option Min Qty": 13,
            "Option Max Qty": 13,
            "Option Sold Out": 14,
            "Parent Group": 22,
            "Parent Option": 22,
            "Depth": 8,
            "Item ID": 26,
            "Group ID": 26,
            "Option ID": 26,
        },
        numeric_cols={"Item Price", "Option Price"},
        int_cols={"Min Selections", "Max Selections", "Default Qty", "Option Min Qty", "Option Max Qty", "Depth"},
        header_color="1D4ED8",
    )

    # 3. Menu Structure (hierarchical outline)
    ws_struct = wb.create_sheet(title="Menu Structure")
    _populate_sheet(
        ws_struct,
        STRUCTURE_COLUMNS,
        dataset.get("structure_rows", []),
        {
            "Level": 18,
            "Menu": 18,
            "Category": 24,
            "Subsection": 18,
            "Item": 28,
            "Modifier Group": 26,
            "Option": 26,
            "Required / Rule": 22,
            "Price": 11,
            "Currency": 9,
            "Notes / Description": 46,
        },
        wrap_cols={"Notes / Description"},
        numeric_cols={"Price"},
        header_color="0F766E",
    )

    # 4. Categories & Menus
    ws_cats = wb.create_sheet(title="Categories & Menus")
    _populate_sheet(
        ws_cats,
        CATEGORY_COLUMNS,
        dataset.get("category_rows", []),
        {
            "Restaurant": 24,
            "Menu": 20,
            "Category": 28,
            "Item Count": 12,
            "Customizable Items": 18,
            "Min Price": 12,
            "Max Price": 12,
            "Avg Price": 12,
            "Currency": 10,
        },
        numeric_cols={"Min Price", "Max Price", "Avg Price"},
        int_cols={"Item Count", "Customizable Items"},
        header_color="334155",
    )

    # 5. Restaurant Info
    ws_info = wb.create_sheet(title="Restaurant Info")
    info_rows = [{"Field": k, "Value": v} for k, v in (dataset.get("store_info") or {}).items()]
    _populate_sheet(
        ws_info,
        INFO_COLUMNS,
        info_rows,
        {"Field": 28, "Value": 74},
        wrap_cols={"Value"},
        header_color="162336",
    )

    return wb


def build_xlsx_bytes(dataset: dict[str, Any]) -> bytes | None:
    wb = _build_workbook(dataset)
    if wb is None:
        return None
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


def write_xlsx(dataset: dict[str, Any], path: Path) -> bool:
    wb = _build_workbook(dataset)
    if wb is None:
        return False
    wb.save(path)
    return True


def export_dataset(
    dataset: dict[str, Any],
    raw_snapshot: dict[str, Any] | None,
    outdir: Path,
    stem: str,
    fmt: str = "both",
    include_extra_csvs: bool = True,
    save_json: bool = False,
) -> list[Path]:
    outdir.mkdir(parents=True, exist_ok=True)
    written: list[Path] = []

    if fmt in ("csv", "both"):
        written.extend(write_csv_bundle(dataset, outdir, stem, include_extra_csvs=include_extra_csvs))

    if fmt in ("xlsx", "both"):
        xlsx_path = outdir / f"{stem}.xlsx"
        if write_xlsx(dataset, xlsx_path):
            written.append(xlsx_path)
        else:
            print("  ! openpyxl not installed -> skipped .xlsx (run: pip3 install openpyxl)")
            if fmt == "xlsx":
                written.extend(write_csv_bundle(dataset, outdir, stem, include_extra_csvs=include_extra_csvs))

    if save_json and raw_snapshot is not None:
        json_path = outdir / f"{stem}_raw.json"
        json_path.write_text(json.dumps(raw_snapshot, indent=2, ensure_ascii=False), encoding="utf-8")
        written.append(json_path)

    return written
