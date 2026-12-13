# Safety

## Defaults

- **Dry run.** `heal` without `--apply` never changes the cluster.
- **Allow-listed namespaces.** Changes are only made in `allowed_namespaces` (default `staging`).
- **Forbidden labels.** A namespace with `env=prod` is refused even if it is listed.
- **Kill switch.** The file at `kill_switch_path` stops every run before the cluster is touched, and is checked again immediately before execution.
- **Keys from the environment only.** Keys are never written to configuration or audit files.

## Guardrails (deterministic, after the models)

| Check | Rule |
|---|---|
| Fault class | Must be one of the known classes. |
| Change path | Must be one of: memory limit, image, liveness or readiness timeout. |
| No-op | A change equal to the current value is escalated. |
| Memory | Increase capped at `max_memory_increase_pct` (default 50%). |
| Probe | Timeout capped at `max_probe_multiplier` (default 2x). |
| Rollback target | Must already exist in the rollout history. |
| Review verdict | Must be `approve`. |
| Server dry run | Must pass before the real patch. |
| Stability | After rollout, every pod Ready, replica count correct, no restarts on pods present at the start. |

A failed check escalates. It never falls through to an apply.

## Rollback

If the rollout or the stability check fails, `heal` restores the revision recorded before the run's change. The result is `failed` with `rollback performed`, and the audit log records the revision.

## What the tool will not do

- Delete resources, scale to zero, or change `replicas`, `securityContext`, RBAC, secrets, or the namespace.
- Retry a failed fix.
- Act on a namespace it has not been allowed to touch.
- Act on a fault outside its playbook. Those are escalated to a human.

## What it cannot guarantee

- **Model judgement.** Triage and planning are model outputs. The guardrails limit what a wrong answer can do, but they cannot make a wrong diagnosis right.
- **Hidden effects.** A change can fix one symptom and break something the tool does not look at. Review the proposed change before you use `--apply` in any environment that matters.
- **Scale.** Tested on single-node kind clusters with one small app. Multi-replica services, load, and multi-cluster setups are not covered.
- **Other tools.** GitOps controllers, admission policies, and autoscalers can fight with a patch. Check them before applying.

## Reporting a problem

Please report safety issues privately, as described in [SECURITY.md](../SECURITY.md).
