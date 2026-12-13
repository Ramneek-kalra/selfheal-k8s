"""Thin wrapper around kubectl. All cluster access goes through this module."""
from __future__ import annotations

import json
import re
import subprocess
from dataclasses import dataclass
from typing import Optional


class KubeError(RuntimeError):
    pass


@dataclass
class CmdResult:
    returncode: int
    stdout: str
    stderr: str

    @property
    def ok(self) -> bool:
        return self.returncode == 0

    @property
    def text(self) -> str:
        return (self.stdout or "") + (self.stderr or "")


class Kube:
    def __init__(self, context: Optional[str] = None, kubectl: str = "kubectl", runner=None):
        self.context = context
        self.kubectl = kubectl
        # runner(argv) -> CmdResult. Injectable so tests need no cluster.
        self._runner = runner or self._run

    def _run(self, argv: list) -> CmdResult:
        p = subprocess.run(argv, capture_output=True, text=True)
        return CmdResult(p.returncode, p.stdout, p.stderr)

    def call(self, *args: str) -> CmdResult:
        argv = [self.kubectl]
        if self.context:
            argv += ["--context", self.context]
        argv += list(args)
        return self._runner(argv)

    def must(self, *args: str) -> str:
        r = self.call(*args)
        if not r.ok:
            raise KubeError(f"kubectl {' '.join(args)} failed: {r.text[-500:]}")
        return r.stdout

    # --- reads ---------------------------------------------------------

    def namespace_labels(self, namespace: str) -> dict:
        out = self.must("get", "namespace", namespace, "-o", "json")
        return json.loads(out).get("metadata", {}).get("labels", {}) or {}

    def get_deployment(self, namespace: str, name: str) -> dict:
        return json.loads(self.must("-n", namespace, "get", "deployment", name, "-o", "json"))

    def pods(self, namespace: str, name: str) -> dict:
        """Map pod name -> (ready, restartCount) for pods labelled app=<name>."""
        r = self.call("-n", namespace, "get", "pods", "-l", f"app={name}", "-o", "json")
        if not r.ok:
            return {}
        res = {}
        for p in json.loads(r.stdout).get("items", []):
            cs = (p.get("status", {}).get("containerStatuses") or [{}])[0]
            res[p["metadata"]["name"]] = (bool(cs.get("ready")), int(cs.get("restartCount", 0)))
        return res

    def evidence(self, namespace: str, name: str) -> str:
        """Text evidence for triage: pods, events, and deployment description."""
        parts = []
        for label, args in [
            ("pods", ["-n", namespace, "get", "pods", "-l", f"app={name}", "-o", "wide"]),
            ("events", ["-n", namespace, "get", "events", "--sort-by=.lastTimestamp"]),
            ("describe-deployment", ["-n", namespace, "describe", "deployment", name]),
        ]:
            r = self.call(*args)
            parts.append(f"## {label}\n{r.text[-4000:]}")
        return "\n".join(parts)

    def revision(self, namespace: str, name: str) -> Optional[str]:
        r = self.call("-n", namespace, "get", "deployment", name, "-o",
                      r"jsonpath={.metadata.annotations.deployment\.kubernetes\.io/revision}")
        value = r.stdout.strip() if r.ok else ""
        return value if value.isdigit() else None

    def rollout_images(self, namespace: str, name: str) -> set:
        """Container images that appear in the rollout history."""
        r = self.call("-n", namespace, "rollout", "history", f"deployment/{name}")
        if not r.ok:
            return set()
        images = set()
        for rev in re.findall(r"^\s*(\d+)\s", r.stdout, re.M):
            d = self.call("-n", namespace, "rollout", "history", f"deployment/{name}", f"--revision={rev}")
            images.update(re.findall(r"Image:\s+(\S+)", d.stdout))
        return images

    # --- writes (only called after guardrails pass) --------------------

    def patch(self, namespace: str, name: str, path: str, value: str, dry_run: bool = False) -> CmdResult:
        body = json.dumps([{"op": "replace", "path": path, "value": value}])
        args = ["-n", namespace, "patch", "deployment", name, "--type=json", "-p", body]
        if dry_run:
            args.append("--dry-run=server")
        return self.call(*args)

    def rollout_status(self, namespace: str, name: str, timeout_seconds: int) -> CmdResult:
        return self.call("-n", namespace, "rollout", "status", f"deployment/{name}",
                         f"--timeout={timeout_seconds}s")

    def rollback_to(self, namespace: str, name: str, revision: str, timeout_seconds: int = 180) -> dict:
        undo = self.call("-n", namespace, "rollout", "undo", f"deployment/{name}", f"--to-revision={revision}")
        status = self.rollout_status(namespace, name, timeout_seconds)
        return {"performed": True, "to_revision": revision, "undo_ok": undo.ok, "status_ok": status.ok,
                "detail": (undo.text + status.text)[-500:]}
