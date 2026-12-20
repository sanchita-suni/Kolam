"""Append-only audit log (one JSONL file per session) and results.csv."""
from __future__ import annotations

import csv
import json
import os
import threading
import time
from datetime import datetime, timezone
from pathlib import Path

RESULT_FIELDS = (
    "session_id", "submitted_at_utc", "plate", "time_to_submit_s",
    "labels_heard", "edits", "answer_sha256",
    "formatter_version", "answer_formatted", "answer_transcript",
)


def utc_now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="milliseconds")


def new_session_id() -> str:
    return datetime.now().strftime("%Y%m%d-%H%M%S") + "-" + os.urandom(2).hex()


class AuditLog:
    """Every line is written with the file opened in append mode, then flushed
    and fsynced, so a crash or power cut loses at most the line in progress.
    Lines are never rewritten."""

    def __init__(self, session_dir, session_id: str):
        self.session_id = session_id
        self.dir = Path(session_dir)
        self.dir.mkdir(parents=True, exist_ok=True)
        self.path = self.dir / "audit.jsonl"
        self._lock = threading.Lock()
        self._seq = 0
        self._t0 = time.monotonic()
        self._file = open(self.path, "a", encoding="utf-8", newline="\n")

    def write(self, event: str, **data) -> dict:
        with self._lock:
            self._seq += 1
            record = {
                "seq": self._seq,
                "ts": utc_now(),
                "t": round(time.monotonic() - self._t0, 3),
                "session": self.session_id,
                "event": event,
            }
            record.update(data)
            if not self._file.closed:
                self._file.write(json.dumps(record, ensure_ascii=False) + "\n")
                self._file.flush()
                os.fsync(self._file.fileno())
            return record

    def close(self) -> None:
        with self._lock:
            if not self._file.closed:
                self._file.close()


def append_result(csv_path, row: dict) -> None:
    csv_path = Path(csv_path)
    is_new = not csv_path.exists() or csv_path.stat().st_size == 0
    if not is_new:
        with open(csv_path, encoding="utf-8", newline="") as handle:
            header = next(csv.reader(handle), [])
        if tuple(header) != RESULT_FIELDS:
            # Written by an earlier version with other columns: keep it, untouched, under another name.
            stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
            csv_path.rename(csv_path.with_name(f"{csv_path.stem}-before-{stamp}{csv_path.suffix}"))
            is_new = True
    with open(csv_path, "a", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=RESULT_FIELDS)
        if is_new:
            writer.writeheader()
        writer.writerow({key: row.get(key, "") for key in RESULT_FIELDS})
        handle.flush()
        os.fsync(handle.fileno())
