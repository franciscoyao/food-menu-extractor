"""Command-line interface for the Food Menu Extractor (Uber Eats, Bolt Food, Glovo)."""

from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path
from typing import Any

from food_extractor.router import fetch_menu, fetch_via_cdp, detect_platform, platform_label
from .exporter import export_dataset, safe_stem
from .models import DEFAULT_TIMEOUT_MS
from .parser import assemble_full_dataset


def load_from_json_file(json_path: Path) -> tuple[dict[str, Any], dict[str, Any]]:
    raw = json.loads(json_path.read_text(encoding="utf-8"))
    if isinstance(raw, dict) and "store_payloads" in raw:
        dataset = assemble_full_dataset(
            raw.get("store_payloads") or [],
            raw.get("item_details") or {},
            source_url=raw.get("url", ""),
            source=raw.get("source", "json"),
        )
    else:
        dataset = assemble_full_dataset([raw], {}, source="json")
    return dataset, raw


def _process_single_url(url: str, args: argparse.Namespace) -> int:
    if not re.match(r"^https?://", url):
        url = "https://" + url

    platform = detect_platform(url)
    extra_args: list[str] = []
    headed = args.headed

    # Uber Eats: support --use-real-chrome which needs the UE-specific profile path
    profile = getattr(args, "profile", None)
    use_real_chrome = getattr(args, "use_real_chrome", False)
    if use_real_chrome and not args.cdp and platform == "ubereats":
        from .browser import REAL_CHROME_PROFILE
        profile = REAL_CHROME_PROFILE
        extra_args = ["--profile-directory=Default"]
        headed = True
        print("Using your everyday Chrome profile (Default). Quit Chrome first if open.")

    print(f"  Platform   : {platform_label(url)}")

    try:
        if args.cdp:
            dataset, raw_snapshot = fetch_via_cdp(
                args.cdp,
                url,
                timeout_ms=args.timeout * 1000,
                sides_mode=args.sides_mode,
                address=args.address,
            )
        else:
            dataset, raw_snapshot = fetch_menu(
                url,
                headed=headed,
                timeout_ms=args.timeout * 1000,
                slow_mo=args.slowmo,
                profile=profile,
                extra_args=extra_args,
                sides_mode=args.sides_mode,
                address=args.address,
            )
    except RuntimeError as exc:
        print(f"  ! Error: {exc}")
        return 1

    rest_name = dataset.get("restaurant_name") or "ubereats_menu"
    print("-" * 60)
    print(f"  Restaurant : {rest_name}")
    if dataset.get("store_uuid"):
        print(f"  Store ID   : {dataset['store_uuid']}")
    print(f"  Categories : {len(dataset['category_rows'])}")
    print(f"  Menu Items : {len(dataset['menu_rows'])}")
    print(f"  Sides/Opts : {len(dataset['side_rows'])}")

    if not dataset["menu_rows"]:
        print(
            "\nNo menu items were extracted. Tips:\n"
            "  - Re-run with --headed to solve any security/CAPTCHA check in the browser.\n"
            "  - Or run `python3 app.py` to use the visual Web Dashboard."
        )
        return 1

    outdir = Path(args.outdir).expanduser().resolve()
    stem = args.output or safe_stem(rest_name)
    written = export_dataset(
        dataset=dataset,
        raw_snapshot=raw_snapshot,
        outdir=outdir,
        stem=stem,
        fmt=args.format,
        include_extra_csvs=not args.single_csv,
        save_json=args.save_json,
    )
    print("-" * 60)
    for p in written:
        print(f"  Saved: {p}")
    return 0


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(
        description="Extract full restaurant info, menus, categories, items, and sides from Uber Eats, Bolt Food, or Glovo."
    )
    parser.add_argument("url", nargs="?", help="Restaurant URL (Uber Eats, Bolt Food, or Glovo)")
    parser.add_argument("--ui", action="store_true", help="Launch the interactive Web Dashboard instead of CLI mode")
    parser.add_argument("--batch", help="Text file with one Uber Eats URL per line")
    parser.add_argument("--from-json", help="Export CSV/Excel offline from a saved raw JSON snapshot")
    parser.add_argument("--address", default="", help="Optional delivery address to set before extracting")
    parser.add_argument("-o", "--output", help="Output file base name (no extension)")
    parser.add_argument("--format", choices=["csv", "xlsx", "both"], default="both", help="Default: both")
    parser.add_argument("--outdir", default=".", help="Output directory. Default: current dir")
    parser.add_argument(
        "--sides-mode",
        choices=["auto", "all", "none"],
        default="auto",
        help="Sides/customizations fetch mode: auto, all, or none. Default: auto",
    )
    parser.add_argument("--single-csv", action="store_true", help="Only write the main <name>.csv")
    parser.add_argument("--save-json", action="store_true", help="Also save raw captured JSON (<name>_raw.json)")
    parser.add_argument("--headed", action="store_true", help="Show the browser window")
    parser.add_argument("--timeout", type=int, default=DEFAULT_TIMEOUT_MS // 1000, help="Timeout in seconds (default 90)")
    parser.add_argument("--slowmo", type=int, default=0, help="Slow down browser actions by N ms")
    parser.add_argument("--profile", default=None, help=f"Browser profile dir (default: {DEFAULT_PROFILE})")
    parser.add_argument("--use-real-chrome", action="store_true", help="Use default Chrome profile (quit Chrome first)")
    parser.add_argument("--cdp", nargs="?", const="http://localhost:9222", default=None, metavar="URL")
    args = parser.parse_args(argv)

    try:
        sys.stdout.reconfigure(line_buffering=True)
    except Exception:
        pass

    if args.ui:
        from .web_ui import run_web_ui
        run_web_ui()
        return

    print("Food Menu Extractor (Uber Eats · Bolt Food · Glovo)")
    print("=" * 60)

    if args.from_json:
        json_path = Path(args.from_json).expanduser().resolve()
        if not json_path.exists():
            sys.exit(f"JSON file not found: {json_path}")
        dataset, raw = load_from_json_file(json_path)
        rest_name = dataset.get("restaurant_name") or json_path.stem
        outdir = Path(args.outdir).expanduser().resolve()
        stem = args.output or safe_stem(rest_name)
        written = export_dataset(
            dataset,
            raw,
            outdir,
            stem,
            args.format,
            include_extra_csvs=not args.single_csv,
            save_json=False,
        )
        print(f"  Restaurant : {rest_name}")
        print(f"  Menu Items : {len(dataset['menu_rows'])}")
        print(f"  Sides/Opts : {len(dataset['side_rows'])}")
        for p in written:
            print(f"  Saved: {p}")
        return

    if args.batch:
        batch_path = Path(args.batch).expanduser().resolve()
        if not batch_path.exists():
            sys.exit(f"Batch file not found: {batch_path}")
        urls = [
            line.strip()
            for line in batch_path.read_text(encoding="utf-8").splitlines()
            if line.strip() and not line.strip().startswith("#")
        ]
        if not urls:
            sys.exit("Batch file contains no URLs.")
        failures = 0
        for idx, u in enumerate(urls, start=1):
            print(f"\n[{idx}/{len(urls)}] Processing: {u}")
            if _process_single_url(u, args) != 0:
                failures += 1
        if failures:
            sys.exit(f"Finished with {failures} failed URL(s).")
        return

    url = args.url or input("Paste the restaurant URL (Uber Eats, Bolt Food, or Glovo): ").strip()
    if not url:
        sys.exit("No URL provided.")
    code = _process_single_url(url, args)
    if code != 0:
        sys.exit(code)
