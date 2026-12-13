"""The heal workflow: triage -> plan -> review -> (optional) apply, verify, roll back on failure.

Every model call and every cluster write goes through this module, so the guardrails
in guardrails.py always run between steps.
"""
from __future__ import annotations

import json
import os
import time
from dataclasses import dataclass, field
from typing import Callable, Optional

from . import guardrails as g
from .audit import Audit
from .config import Config
from .prompts import PLANNER, REVIEWER, TRIAGE
from .kube import KubeError
from .providers import ProviderError

@dataclass
class Outcome:
    result: str  # proposed | recovered | failed | escalated | not_run | halted | dry_run_failed | refused
    reason: str
    steps: dict = field(default_factory=dict)
    change: Optional[dict] = None
    rollback: Optional[dict] = None
    commands: list = field(default_factory=list)

    @property
    def exit_code(self) -> int:
        return {"proposed": 0, "recovered": 0}.get(self.result, 1)


def _parse(text: str) -> dict:
    start = text.find("{")
    if start < 0:
        raise ValueError("no JSON object in model output")
    obj, _ = json.JSONDecoder().raw_decode(text[start:])
    return obj


def _step(provider, audit: Audit, name: str, system: str, user: str) -> dict:
    text, usage = provider.complete(system, user)
    obj = _parse(text)
    audit.write(step=name, model=provider.model, usage=usage)
    return obj


def heal(cfg: Config, kube, provider, namespace: str, deployment: str, *, apply: bool,
         run_dir: str, sleep: Callable[[float], None] = time.sleep) -> Outcome:
    """Run the workflow. Any model or parsing error becomes a recorded escalation, never a crash."""
    audit = Audit(run_dir)
    try:
        return _heal(cfg, kube, provider, namespace, deployment, apply=apply, audit=audit, sleep=sleep)
    except (ProviderError, ValueError) as e:
        out = Outcome(result="escalated", reason=f"model step failed: {e}")
        audit.summary(out)
        return out
    except KubeError as e:
        # A failed kubectl call stops the run and is recorded. If it happened after a patch
        # was applied, the reason says so, so the operator checks the Deployment's state.
        out = Outcome(result="escalated", reason=f"cluster command failed: {e}")
        audit.summary(out)
        return out


def _heal(cfg: Config, kube, provider, namespace: str, deployment: str, *, apply: bool,
          audit: Audit, sleep: Callable[[float], None]) -> Outcome:
    out = Outcome(result="", reason="")

    def finish(result: str, reason: str) -> Outcome:
        out.result, out.reason = result, reason
        audit.summary(out)
        return out

    # 1. Kill switch, before anything else.
    if g.kill_switch_present(cfg.kill_switch_path):
        return finish("halted", f"kill switch present at {cfg.kill_switch_path}")

    # 2. Namespace guard. Reads are fine anywhere; changes need an allow-listed, unlabelled namespace.
    labels = kube.namespace_labels(namespace)
    gate = g.check_namespace(namespace, labels, cfg.allowed_namespaces, cfg.forbidden_labels, apply)
    if not gate.ok:
        return finish("refused", gate.reason)

    # 3. Evidence and triage.
    triage = _step(provider, audit, "01-triage", TRIAGE,
                   f"Namespace: {namespace}. Deployment: {deployment}.\n\n{kube.evidence(namespace, deployment)}")
    out.steps["triage"] = triage
    gate = g.check_fault_class(triage.get("fault_class", ""))
    if not gate.ok:
        return finish("escalated", gate.reason)
    if triage.get("needs_human"):
        return finish("escalated", f"triage needs a human for {triage.get('fault_class')}")

    # 4. Plan. Current state is passed in so the planner works from facts, not guesses.
    dep = kube.get_deployment(namespace, deployment)
    images = sorted(kube.rollout_images(namespace, deployment))
    plan_input = (f"Triage: {json.dumps(triage)}\n\nDeployment (JSON, truncated):\n"
                  f"{json.dumps(dep)[:6000]}\n\nRollout images: {images}")
    plan = _step(provider, audit, "02-planner", PLANNER, plan_input)
    out.steps["plan"] = plan
    if plan.get("action") != "patch":
        return finish("not_run", f"planner action '{plan.get('action')}'")
    change = plan.get("change") or {}
    current = _current_value(dep, change.get("path", ""))
    gate = g.check_change(change, current)
    if not gate.ok:
        return finish("escalated", gate.reason)
    out.change = change

    # 5. Review. The model verdict is required, and deterministic checks run as a second gate.
    review_input = (f"Planner output: {json.dumps(plan)}\n\n"
                    f"Allowed JSON pointers: {json.dumps(sorted(g.ALLOWED_POINTERS))}\n"
                    f"Policy: memory increase max {cfg.max_memory_increase_pct}%, "
                    f"probe multiplier max {cfg.max_probe_multiplier}x, forbidden labels {cfg.forbidden_labels}\n"
                    f"Namespace labels: {labels}\n"
                    f"Deployment (JSON, truncated): {json.dumps(dep)[:6000]}\n"
                    f"Rollout images: {images}\nrollback_target: {plan.get('rollback_target')}")
    verdict = _step(provider, audit, "03-policy-review", REVIEWER, review_input)
    out.steps["review"] = verdict
    if verdict.get("verdict") != "approve":
        return finish("not_run", f"review verdict '{verdict.get('verdict')}'")
    if change["path"].endswith("/memory"):
        gate = g.check_memory_bound(current, change["value"], cfg.max_memory_increase_pct)
        if not gate.ok:
            return finish("escalated", gate.reason)
    if change["path"].endswith("timeoutSeconds"):
        gate = g.check_probe_bound(current, change["value"], cfg.max_probe_multiplier)
        if not gate.ok:
            return finish("escalated", gate.reason)
    gate = g.check_rollback_target(change, plan.get("rollback_target"), set(images))
    if not gate.ok:
        return finish("escalated", gate.reason)

    if not apply:
        return finish("proposed", "dry run: no change made; re-run with --apply to execute")

    # 6. Execute. Kill switch again, then server dry-run, then apply, then verify.
    if g.kill_switch_present(cfg.kill_switch_path):
        return finish("halted", "kill switch present before execution")
    pre_revision = kube.revision(namespace, deployment)
    dry = kube.patch(namespace, deployment, change["path"], change["value"], dry_run=True)
    out.commands.append(f"patch {change['path']} (server dry-run) rc={dry.returncode}")
    if not dry.ok:
        return finish("dry_run_failed", "server dry-run rejected the patch")
    applied = kube.patch(namespace, deployment, change["path"], change["value"])
    out.commands.append(f"patch {change['path']} rc={applied.returncode}")
    if not applied.ok:
        return finish("failed", "apply failed; nothing was changed")

    status = kube.rollout_status(namespace, deployment, cfg.rollout_timeout_seconds)
    out.commands.append(f"rollout status rc={status.returncode}")
    stable = _stable(kube, namespace, deployment, replicas=int(dep.get("spec", {}).get("replicas", 1)),
                     window=cfg.stability_window_seconds, sleep=sleep, status_ok=status.ok)
    if stable:
        return finish("recovered", "rollout complete, pods ready, restarts stable")

    # 7. Failed: restore the revision from before this run's change.
    if pre_revision is None:
        out.rollback = {"performed": False, "reason": "pre-change revision unknown"}
    else:
        out.rollback = kube.rollback_to(namespace, deployment, pre_revision)
        out.commands.append(f"rollback to revision {pre_revision}")
    return finish("failed", "rollout or restart check failed; rollback "
                  + ("performed" if out.rollback and out.rollback.get("performed") else "not performed"))


def _current_value(dep: dict, pointer: str) -> Optional[str]:
    cur = dep
    try:
        for part in pointer.lstrip("/").split("/"):
            cur = cur[int(part)] if isinstance(cur, list) else cur[part]
    except (KeyError, IndexError, ValueError, TypeError):
        return None
    return None if cur is None else str(cur)


def _stable(kube, namespace: str, deployment: str, replicas: int, window: int,
            sleep: Callable[[float], None], status_ok: bool) -> bool:
    """Every current pod Ready, the count matches replicas, and no pod present at the start restarted."""
    if not status_ok:
        return False
    first = kube.pods(namespace, deployment)
    sleep(window)
    second = kube.pods(namespace, deployment)
    if len(second) != replicas or not all(ready for ready, _ in second.values()):
        return False
    return all(second[name][1] == count for name, (_, count) in first.items() if name in second)
