"""Test doubles: a fake cluster and a scripted model provider. No cluster or API key needed."""
import json

from selfheal.kube import CmdResult


class FakeKube:
    def __init__(self, labels=None, memory="64Mi", replicas=2, revision="3",
                 images=("nginx:1.27-alpine",), apply_ok=True, dry_ok=True, rollout_ok=True,
                 pods_after=None):
        self.labels = labels if labels is not None else {"env": "staging"}
        self.memory = memory
        self.replicas = replicas
        self.revision_value = revision
        self.images = set(images)
        self.apply_ok = apply_ok
        self.dry_ok = dry_ok
        self.rollout_ok = rollout_ok
        self.pods_after = pods_after
        self.patches = []
        self.rolled_back_to = None
        self._pod_calls = 0

    def namespace_labels(self, namespace):
        return dict(self.labels)

    def evidence(self, namespace, name):
        return "## events\nBackOff restarting failed container web"

    def get_deployment(self, namespace, name):
        return {"spec": {"replicas": self.replicas, "template": {"spec": {"containers": [
            {"image": "nginx:1.27-alpine", "resources": {"limits": {"memory": self.memory}},
             "livenessProbe": {"timeoutSeconds": 1}}]}}}}

    def rollout_images(self, namespace, name):
        return set(self.images)

    def revision(self, namespace, name):
        return self.revision_value

    def patch(self, namespace, name, path, value, dry_run=False):
        self.patches.append((path, value, dry_run))
        ok = self.dry_ok if dry_run else self.apply_ok
        return CmdResult(0 if ok else 1, "", "" if ok else "invalid value")

    def rollout_status(self, namespace, name, timeout_seconds):
        return CmdResult(0 if self.rollout_ok else 1, "", "")

    def pods(self, namespace, name):
        self._pod_calls += 1
        if self.pods_after is not None and self._pod_calls > 1:
            return self.pods_after
        return {f"web-{i}": (True, 0) for i in range(self.replicas)}

    def rollback_to(self, namespace, name, revision, timeout_seconds=180):
        self.rolled_back_to = revision
        return {"performed": True, "to_revision": revision, "undo_ok": True, "status_ok": True, "detail": ""}


class ScriptedProvider:
    """Returns the scripted replies in order. Each reply is a dict (JSON-encoded) or a raw string."""
    name = "fake"

    def __init__(self, replies, model="fake-model"):
        self.replies = list(replies)
        self.model = model
        self.calls = 0

    def complete(self, system, user):
        self.calls += 1
        reply = self.replies.pop(0)
        text = reply if isinstance(reply, str) else json.dumps(reply)
        return text, {"input_tokens": 10, "output_tokens": 5}


def triage(fault="OOMKilled", needs_human=False):
    return {"fault_class": fault, "evidence": ["x"], "affected_container": "web",
            "confidence": "high", "needs_human": needs_human}


def plan(path="/spec/template/spec/containers/0/resources/limits/memory", value="96Mi",
         action="patch", rollback_target=None):
    change = {"path": path, "value": value} if action == "patch" else None
    return {"fault_class": "OOMKilled", "action": action, "change": change,
            "rationale": "test", "rollback_target": rollback_target}


def review(verdict="approve"):
    return {"verdict": verdict, "failed_checks": [], "reasoning": "test"}
