# selfheal-k8s

[![CI](https://github.com/Ramneek-kalra/selfheal-k8s/actions/workflows/ci.yml/badge.svg)](https://github.com/Ramneek-kalra/selfheal-k8s/actions/workflows/ci.yml)
![License: MIT](https://img.shields.io/badge/license-MIT-blue.svg)
![Python 3.10+](https://img.shields.io/badge/python-3.10%2B-blue.svg)

Guarded, LLM-assisted self-healing for Kubernetes Deployments.

![selfheal-k8s demo](docs/demo/selfheal-demo.gif)

*The fault injection and pod states are live output from a kind cluster. The decision steps after them are replayed output from a live test run, and are labelled as such in the recording.*

`selfheal` watches one Deployment, classifies the fault, proposes a single small change, checks that change against deterministic guardrails, and only then applies it. If the rollout does not recover, it rolls the Deployment back to the revision it had before the run.

It is **dry-run by default**. Nothing changes in your cluster unless you pass `--apply`.

## How it works

```
 triage  ->  planner  ->  policy review  ->  [code guardrails]  ->  apply  ->  verify  ->  rollback if failed
 (model)     (model)      (model)            (deterministic)       (kubectl)   (kubectl)
```

- **Triage** reads pod status, events, and the Deployment description, and classifies the fault (OOMKilled, ImagePullBackOff, CrashLoopBackOff, ProbeFailure, NodePressure, Unknown).
- **Planner** proposes one change from a fixed list of JSON pointers: a memory limit, an image tag, or a probe timeout. Anything outside the playbook is escalated.
- **Policy review** is an adversarial second model pass. Its verdict is required, and it can only approve, reject, or escalate.
- **Code guardrails** run after the models, and model output cannot override them: allowed fields, memory increase cap, probe multiplier cap, no-op detection, and rollback-target checks.
- **Apply** runs a server-side dry run first, then the patch, then waits for rollout, then checks that every pod is Ready and that restart counts have not grown.
- **Rollback** restores the revision from before the run if the rollout or the stability check fails.

Every model call and every cluster write is recorded in `.selfheal/runs/<run>/audit.jsonl`, with the model name and token usage for each step.

## Quick start

```bash
pip install selfheal-k8s
export OPENAI_API_KEY=...           # or ANTHROPIC_API_KEY, with --provider anthropic

selfheal diagnose -n staging -d web                  # read-only: what would it do?
selfheal heal     -n staging -d web                  # dry run: proposes, changes nothing
selfheal heal     -n staging -d web --apply          # applies if every check passes
```

Only namespaces listed in `allowed_namespaces` (default: `staging`) can be changed. Namespaces labelled `env=prod` are refused even if they are listed.

### Configuration (`selfheal.yaml`, optional)

```yaml
provider: openai               # or anthropic
model: gpt-6.3-astra           # any model ID your provider accepts
allowed_namespaces: [staging]
forbidden_labels: {env: prod}
max_memory_increase_pct: 50
max_probe_multiplier: 2
rollout_timeout_seconds: 300
stability_window_seconds: 60
kill_switch_path: .selfheal/HALT
```

API keys are read only from environment variables. They are never read from or written to configuration files.

### Kill switch

Create the file named in `kill_switch_path` (default `.selfheal/HALT`) to stop every run before it touches the cluster. Delete it to resume.

## Try it on a disposable cluster

The `lab` commands inject known faults into a Deployment called `web`, so you can see the workflow work end to end. They refuse any namespace that is not allow-listed.

```bash
kind create cluster --name selfheal
kubectl create namespace staging
kubectl label namespace staging env=staging

selfheal lab list
selfheal lab reset  -n staging -d web
selfheal lab inject F01 -n staging -d web        # OOM: memory limit below the app's working set
selfheal heal -n staging -d web --apply
```

## Safety

See [docs/safety.md](docs/safety.md) for the full list of guardrails, what the tool will never do, and what it cannot guarantee.

## Status

Version 0.1.0. The core workflow, guardrails, rollback, and lab harness are tested with a fake cluster and fake model (see `pytest`). Live model behaviour depends on the provider and model you choose, and should be checked on your own clusters before you rely on it.

## Development

```bash
python3 -m venv .venv && . .venv/bin/activate
pip install -e ".[dev]"
pytest -q
```

## Licence

MIT. See [LICENSE](LICENSE).
