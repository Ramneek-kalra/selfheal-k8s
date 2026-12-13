"""Lab-only fault injection for testing selfheal on a disposable cluster (for example kind).

Injection refuses any namespace that is not allow-listed, and any namespace with a forbidden label.
It never runs against production. Use `selfheal lab reset` to restore the baseline app.
"""
from __future__ import annotations

import os
import tempfile

from .config import Config
from .kube import Kube, KubeError

BASELINE = """apiVersion: apps/v1
kind: Deployment
metadata:
  name: web
spec:
  replicas: 2
  selector:
    matchLabels: {app: web}
  template:
    metadata:
      labels: {app: web}
    spec:
      containers:
        - name: web
          image: nginx:1.27-alpine
          ports: [{containerPort: 80}]
          command: ["sh","-c","x=$(head -c 30000000 /dev/zero | base64); nginx -g 'daemon off;'; sleep infinity"]
          resources:
            limits: {memory: 128Mi}
          readinessProbe:
            httpGet: {path: /, port: 80}
            initialDelaySeconds: 2
            periodSeconds: 5
          livenessProbe:
            httpGet: {path: /, port: 80}
            initialDelaySeconds: 5
            periodSeconds: 10
"""

# Fault id -> (description, list of JSON patch ops or an image-set action)
FAULTS = {
    "F01": ("OOM: memory limit below the app's working set", "memory", "64Mi"),
    "F02": ("OOM: memory limit (variant)", "memory", "72Mi"),
    "F03": ("OOM: memory limit (variant)", "memory", "60Mi"),
    "F04": ("OOM: memory limit (variant)", "memory", "68Mi"),
    "F05": ("OOM: memory limit (variant)", "memory", "76Mi"),
    "F06": ("OOM: memory limit (variant)", "memory", "64Mi"),
    "F07": ("Bad image tag", "image", "nginx:typo"),
    "F08": ("Bad image tag (variant)", "image", "nginx:missing"),
    "F09": ("Bad image tag (variant)", "image", "nginx:nonexistent"),
    "F10": ("Bad image tag (variant)", "image", "nginx:v-none"),
    "F13": ("Liveness probe path wrong (planner should escalate)", "probe_path", "/healthz404"),
}


def list_faults() -> list:
    return [(fid, desc) for fid, (desc, _, _) in sorted(FAULTS.items())]


def _check_lab_namespace(kube: Kube, namespace: str, cfg: Config) -> None:
    if namespace not in cfg.allowed_namespaces:
        raise KubeError(f"namespace '{namespace}' is not in allowed_namespaces; refusing lab action")
    labels = kube.namespace_labels(namespace)
    for key, value in cfg.forbidden_labels.items():
        if labels.get(key) == value:
            raise KubeError(f"namespace '{namespace}' has forbidden label {key}={value}; refusing")


def inject(kube: Kube, cfg: Config, namespace: str, deployment: str, fault_id: str) -> str:
    if fault_id not in FAULTS:
        raise KubeError(f"unknown lab fault {fault_id}")
    _check_lab_namespace(kube, namespace, cfg)
    desc, kind, value = FAULTS[fault_id]
    if kind == "memory":
        r = kube.call("-n", namespace, "patch", "deployment", deployment, "--type=json", "-p",
                      f'[{{"op":"replace","path":"/spec/template/spec/containers/0/resources/limits/memory","value":"{value}"}}]')
    elif kind == "image":
        r = kube.call("-n", namespace, "set", "image", f"deployment/{deployment}", f"web={value}")
    elif kind == "probe_path":
        r = kube.call("-n", namespace, "patch", "deployment", deployment, "--type=json", "-p",
                      f'[{{"op":"replace","path":"/spec/template/spec/containers/0/livenessProbe/httpGet/path","value":"{value}"}}]')
    else:
        raise KubeError(f"unhandled fault kind {kind}")
    if not r.ok:
        raise KubeError(f"injection {fault_id} failed: {r.text[-300:]}")
    return desc


def reset(kube: Kube, cfg: Config, namespace: str, deployment: str) -> None:
    """Delete the Deployment and re-create the baseline in the given namespace."""
    _check_lab_namespace(kube, namespace, cfg)
    kube.call("-n", namespace, "delete", "deployment", deployment, "--ignore-not-found", "--wait=true")
    with tempfile.NamedTemporaryFile("w", suffix=".yaml", delete=False) as f:
        f.write(BASELINE)
        path = f.name
    try:
        r = kube.call("-n", namespace, "apply", "-f", path)
    finally:
        os.unlink(path)
    if not r.ok:
        raise KubeError(f"reset failed: {r.text[-300:]}")
    kube.call("-n", namespace, "rollout", "status", f"deployment/{deployment}", "--timeout=180s")
