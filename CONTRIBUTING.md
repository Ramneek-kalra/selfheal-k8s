# Contributing

Thanks for helping. The bar is simple: a change should keep the tests green, keep the guardrails intact, and say what it changes on a real cluster.

## Setup

```bash
python3 -m venv .venv && . .venv/bin/activate
pip install -e ".[dev]"
pytest -q
```

No cluster and no API key are needed for the tests. They use a fake cluster and a scripted model.

## Rules for changes

1. **Guardrails stay in code.** Anything that decides whether a change is safe belongs in `selfheal/guardrails.py` or `selfheal/workflow.py`, not in a prompt.
2. **New behaviour needs a test,** and so does any change to a guardrail.
3. **No secrets in the repo.** Keys come from the environment. Never commit `.selfheal/` run output.
4. **Describe real-cluster testing** in your pull request: which cluster, which fault, and the audit output. "Tests pass" is not enough for a change to the executor.

## Adding a fault to the lab

Add an entry to `FAULTS` in `selfheal/lab.py` and a test in `tests/`. A lab fault must only touch an allow-listed namespace, and it must have an expected outcome written before you run it.
