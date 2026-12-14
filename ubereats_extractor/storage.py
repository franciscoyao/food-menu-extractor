"""Local persistence for scraped restaurant datasets and job history."""

from __future__ import annotations

import json
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from .exporter import export_dataset, safe_stem
from .parser import assemble_full_dataset

DEFAULT_DATA_DIR = Path(__file__).resolve().parent.parent / "exports"


class ScrapeStorage:
    """Stores scraped snapshots, exported files, and searchable history on disk."""

    def __init__(self, base_dir: Path | None = None):
        self.base_dir = (base_dir or DEFAULT_DATA_DIR).resolve()
        self.base_dir.mkdir(parents=True, exist_ok=True)
        self.history_file = self.base_dir / "history.json"

    def _read_history(self) -> list[dict[str, Any]]:
        if not self.history_file.exists():
            return []
        try:
            data = json.loads(self.history_file.read_text(encoding="utf-8"))
            return data if isinstance(data, list) else []
        except Exception:
            return []

    def _write_history(self, items: list[dict[str, Any]]) -> None:
        self.history_file.write_text(
            json.dumps(items[:100], indent=2, ensure_ascii=False), encoding="utf-8"
        )

    def list_history(self) -> list[dict[str, Any]]:
        return self._read_history()

    def save_result(
        self,
        url: str,
        dataset: dict[str, Any],
        raw_snapshot: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        job_id = uuid.uuid4().hex[:10]
        rest_name = dataset.get("restaurant_name") or "ubereats_menu"
        stem = safe_stem(rest_name)
        job_dir = self.base_dir / f"{stem}_{job_id}"
        job_dir.mkdir(parents=True, exist_ok=True)

        written = export_dataset(
            dataset=dataset,
            raw_snapshot=raw_snapshot,
            outdir=job_dir,
            stem=stem,
            fmt="both",
            include_extra_csvs=True,
            save_json=raw_snapshot is not None,
        )

        # Save processed dataset JSON for instant reload in Web UI.
        dataset_path = job_dir / "dataset.json"
        dataset_path.write_text(
            json.dumps(dataset, indent=2, ensure_ascii=False), encoding="utf-8"
        )

        info = dataset.get("store_info", {})
        entry = {
            "id": job_id,
            "platform": dataset.get("platform", "ubereats"),
            "stem": stem,
            "dir": str(job_dir),
            "url": url,
            "restaurant_name": rest_name,
            "rating": info.get("Rating", ""),
            "address": info.get("Full Address", ""),
            "currency": info.get("Currency", ""),
            "item_count": len(dataset.get("menu_rows", [])),
            "side_count": len(dataset.get("side_rows", [])),
            "category_count": len(dataset.get("category_rows", [])),
            "created_at": datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S UTC"),
            "files": [p.name for p in written],
        }
        history = [h for h in self._read_history() if h.get("id") != job_id]
        history.insert(0, entry)
        self._write_history(history)
        return entry

    def load_dataset(self, job_id: str) -> tuple[dict[str, Any], dict[str, Any]] | None:
        entry = next((h for h in self._read_history() if h.get("id") == job_id), None)
        if not entry:
            return None
        job_dir = Path(entry["dir"])
        ds_file = job_dir / "dataset.json"
        if ds_file.exists():
            return entry, json.loads(ds_file.read_text(encoding="utf-8"))
        # Rebuild from raw JSON if dataset.json missing.
        raw_files = list(job_dir.glob("*_raw.json"))
        if raw_files:
            raw = json.loads(raw_files[0].read_text(encoding="utf-8"))
            ds = assemble_full_dataset(
                raw.get("store_payloads") or [],
                raw.get("item_details") or {},
                source_url=raw.get("url", ""),
                source=raw.get("source", "api"),
            )
            return entry, ds
        return None

    def delete_job(self, job_id: str) -> bool:
        history = self._read_history()
        kept = [h for h in history if h.get("id") != job_id]
        if len(kept) == len(history):
            return False
        self._write_history(kept)
        return True
