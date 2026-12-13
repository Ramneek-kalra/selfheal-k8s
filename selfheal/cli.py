"""Command-line interface: `selfheal heal|diagnose|lab`."""
from __future__ import annotations

import argparse
import json
import os
import sys
from datetime import datetime, timezone

from . import __version__
from . import lab as lab_mod
from .config import load_config
from .kube import Kube, KubeError
from .providers import ProviderError, get_provider
from .workflow import heal

EXIT_CODES = {"proposed": 0, "recovered": 0}


def _run_dir(cfg, name: str) -> str:
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    return os.path.join(cfg.audit_dir, f"{stamp}-{name}")


def cmd_heal(args) -> int:
    cfg = load_config(args.config)
    if args.provider:
        cfg.provider = args.provider
    if args.model:
        cfg.model = args.model
    kube = Kube(context=args.context)
    provider = get_provider(cfg.provider, cfg.resolved_model)
    try:
        outcome = heal(cfg, kube, provider, args.namespace, args.deployment,
                       apply=args.apply, run_dir=_run_dir(cfg, args.deployment))
    except (KubeError, ProviderError) as e:
        print(json.dumps({"result": "error", "reason": str(e)}))
        return 2
    print(json.dumps({"result": outcome.result, "reason": outcome.reason, "change": outcome.change}, indent=2))
    return EXIT_CODES.get(outcome.result, 1)


def cmd_lab(args) -> int:
    cfg = load_config(args.config)
    kube = Kube(context=args.context)
    try:
        if args.lab_cmd == "list":
            for fid, desc in lab_mod.list_faults():
                print(f"{fid}  {desc}")
        elif args.lab_cmd == "inject":
            desc = lab_mod.inject(kube, cfg, args.namespace, args.deployment, args.fault)
            print(json.dumps({"injected": args.fault, "description": desc}))
        elif args.lab_cmd == "reset":
            if args.deployment != "web":
                raise KubeError("lab reset restores the 'web' baseline; use --deployment web")
            lab_mod.reset(kube, cfg, args.namespace, args.deployment)
            print(json.dumps({"reset": "ok"}))
    except KubeError as e:
        print(json.dumps({"result": "refused", "reason": str(e)}))
        return 3
    return 0


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="selfheal", description="Guarded self-healing for Kubernetes Deployments.")
    p.add_argument("--version", action="version", version=f"selfheal-k8s {__version__}")
    p.add_argument("--config", default=None, help="path to selfheal.yaml (default: ./selfheal.yaml if present)")
    p.add_argument("--context", default=None, help="kubectl context to use")
    sub = p.add_subparsers(dest="command", required=True)

    for name, help_text, apply_flag in [
        ("diagnose", "triage, plan, and review a Deployment. Changes nothing.", False),
        ("heal", "diagnose, then apply the approved change with rollback. Use --apply to change the cluster.", True),
    ]:
        sp = sub.add_parser(name, help=help_text)
        sp.add_argument("-n", "--namespace", required=True)
        sp.add_argument("-d", "--deployment", required=True)
        sp.add_argument("--provider", choices=["openai", "anthropic"], default=None)
        sp.add_argument("--model", default=None)
        if apply_flag:
            sp.add_argument("--apply", action="store_true", help="actually change the cluster (default: dry run)")
        else:
            sp.set_defaults(apply=False)
        sp.set_defaults(func=cmd_heal)

    lab = sub.add_parser("lab", help="disposable-cluster fault injection (refuses non-allow-listed namespaces)")
    lab_sub = lab.add_subparsers(dest="lab_cmd", required=True)
    lab_sub.add_parser("list", help="list lab faults")
    inj = lab_sub.add_parser("inject", help="inject a lab fault")
    inj.add_argument("fault")
    inj.add_argument("-n", "--namespace", required=True)
    inj.add_argument("-d", "--deployment", default="web")
    rs = lab_sub.add_parser("reset", help="restore the lab baseline")
    rs.add_argument("-n", "--namespace", required=True)
    rs.add_argument("-d", "--deployment", default="web")
    lab.set_defaults(func=cmd_lab)
    return p


def main(argv=None) -> int:
    args = build_parser().parse_args(argv)
    return args.func(args)


if __name__ == "__main__":
    sys.exit(main())
