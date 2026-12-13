"""Append-only audit trail. One JSON object per line: each model step, plus the final summary."""
from __future__ import annotations

import json
import os
from datetime import datetime, timezone


def _now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


class Audit:
    def __init__(self, run_dir: str):
        self.run_dir = run_dir
        os.makedirs(run_dir, exist_ok=True)
        self.path = os.path.join(run_dir, "audit.jsonl")

    def write(self, **record) -> None:
        record.setdefault("timestamp", _now())
        with open(self.path, "a") as f:
            f.write(json.dumps(record) + "\n")

    def summary(self, outcome) -> None:
        self.write(step="summary", result=outcome.result, reason=outcome.reason,
                   change=outcome.change, rollback=outcome.rollback, commands=outcome.commands)
