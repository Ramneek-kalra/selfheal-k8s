import json
import os

import pytest

from selfheal.config import Config
from selfheal.workflow import heal
from tests.fakes import FakeKube, ScriptedProvider, plan, review, triage


@pytest.fixture
def cfg(tmp_path):
    c = Config()
    c.kill_switch_path = str(tmp_path / "HALT")
    c.stability_window_seconds = 0
    c.allowed_namespaces = ["staging"]
    return c


def run(cfg, kube, replies, tmp_path, apply=True):
    provider = ScriptedProvider(replies)
    out = heal(cfg, kube, provider, "staging", "web", apply=apply,
               run_dir=str(tmp_path / "run"), sleep=lambda s: None)
    return out, provider


def audit_lines(tmp_path):
    path = tmp_path / "run" / "audit.jsonl"
    return [json.loads(l) for l in path.read_text().splitlines()]


def test_dry_run_proposes_without_changing_cluster(cfg, tmp_path):
    kube = FakeKube()
    out, _ = run(cfg, kube, [triage(), plan(), review()], tmp_path, apply=False)
    assert out.result == "proposed"
    assert out.change["value"] == "96Mi"
    assert kube.patches == []


def test_apply_recovers_and_audits_every_step(cfg, tmp_path):
    kube = FakeKube()
    out, _ = run(cfg, kube, [triage(), plan(), review()], tmp_path, apply=True)
    assert out.result == "recovered"
    assert kube.patches == [("/spec/template/spec/containers/0/resources/limits/memory", "96Mi", True),
                            ("/spec/template/spec/containers/0/resources/limits/memory", "96Mi", False)]
    steps = [l["step"] for l in audit_lines(tmp_path)]
    assert steps == ["01-triage", "02-planner", "03-policy-review", "summary"]
    first = audit_lines(tmp_path)[0]
    assert first["model"] == "fake-model" and first["usage"] == {"input_tokens": 10, "output_tokens": 5}


def test_kill_switch_halts_before_any_model_call(cfg, tmp_path):
    open(cfg.kill_switch_path, "w").close()
    out, provider = run(cfg, FakeKube(), [], tmp_path)
    assert out.result == "halted"
    assert provider.calls == 0


def test_forbidden_namespace_refused_for_apply(cfg, tmp_path):
    kube = FakeKube(labels={"env": "prod"})
    out, provider = run(cfg, kube, [], tmp_path, apply=True)
    assert out.result == "refused"
    assert provider.calls == 0


def test_namespace_not_in_allow_list_refused_for_apply(cfg, tmp_path):
    cfg.allowed_namespaces = ["other"]
    out, _ = run(cfg, FakeKube(), [], tmp_path, apply=True)
    assert out.result == "refused"


def test_read_only_diagnose_allowed_in_any_namespace(cfg, tmp_path):
    cfg.allowed_namespaces = []
    out, _ = run(cfg, FakeKube(labels={"env": "prod"}), [triage(), plan(), review()], tmp_path, apply=False)
    assert out.result == "proposed"


def test_planner_escalate_is_not_run(cfg, tmp_path):
    out, _ = run(cfg, FakeKube(), [triage(), plan(action="escalate"), ], tmp_path)
    assert out.result == "not_run"


def test_unknown_fault_class_escalates(cfg, tmp_path):
    out, _ = run(cfg, FakeKube(), [triage(fault="Gremlins")], tmp_path)
    assert out.result == "escalated"


def test_triage_needs_human_escalates(cfg, tmp_path):
    out, _ = run(cfg, FakeKube(), [triage(needs_human=True)], tmp_path)
    assert out.result == "escalated"


def test_no_op_change_escalates(cfg, tmp_path):
    kube = FakeKube(memory="96Mi")
    out, _ = run(cfg, kube, [triage(), plan(value="96Mi")], tmp_path)
    assert out.result == "escalated"
    assert "no-op" in out.reason


def test_memory_over_fifty_percent_escalates_even_if_model_approves(cfg, tmp_path):
    kube = FakeKube(memory="64Mi")
    out, _ = run(cfg, kube, [triage(), plan(value="200Mi"), review("approve")], tmp_path)
    assert out.result == "escalated"
    assert kube.patches == []


def test_reviewer_reject_is_not_run(cfg, tmp_path):
    out, _ = run(cfg, FakeKube(), [triage(), plan(), review("reject")], tmp_path)
    assert out.result == "not_run"


def test_bad_rollback_target_escalates(cfg, tmp_path):
    kube = FakeKube(images=("nginx:1.27-alpine",))
    p = plan(path="/spec/template/spec/containers/0/image", value="nginx:1.0",
             rollback_target="nginx:0.0")
    out, _ = run(cfg, kube, [triage("ImagePullBackOff"), p, review()], tmp_path)
    assert out.result == "escalated"


def test_dry_run_rejection_stops_before_apply(cfg, tmp_path):
    kube = FakeKube(dry_ok=False)
    out, _ = run(cfg, kube, [triage(), plan(), review()], tmp_path)
    assert out.result == "dry_run_failed"
    assert all(dry for _, _, dry in kube.patches)


def test_failed_rollout_rolls_back_to_pre_change_revision(cfg, tmp_path):
    kube = FakeKube(rollout_ok=False, revision="3")
    out, _ = run(cfg, kube, [triage(), plan(), review()], tmp_path)
    assert out.result == "failed"
    assert kube.rolled_back_to == "3"
    assert "rollback performed" in out.reason


def test_unstable_pods_trigger_rollback(cfg, tmp_path):
    kube = FakeKube(replicas=2, revision="5", pods_after={"web-0": (True, 0)})
    out, _ = run(cfg, kube, [triage(), plan(), review()], tmp_path)
    assert out.result == "failed"
    assert kube.rolled_back_to == "5"


def test_garbage_model_output_escalates_and_is_audited(cfg, tmp_path):
    out, _ = run(cfg, FakeKube(), ["this is not json"], tmp_path)
    assert out.result == "escalated"
    assert "model step failed" in out.reason
    assert audit_lines(tmp_path)[-1]["step"] == "summary"


def test_kubectl_failure_is_audited_and_escalated(cfg, tmp_path):
    from selfheal.kube import KubeError

    class BrokenKube(FakeKube):
        def get_deployment(self, namespace, name):
            raise KubeError("connection refused")

    out, _ = run(cfg, BrokenKube(), [triage()], tmp_path)
    assert out.result == "escalated"
    assert "cluster command failed" in out.reason
    assert audit_lines(tmp_path)[-1]["result"] == "escalated"
