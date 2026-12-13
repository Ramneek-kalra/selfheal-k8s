from selfheal import guardrails as g


def test_memory_bound_allows_exactly_fifty_percent():
    assert g.check_memory_bound("64Mi", "96Mi", 50).ok


def test_memory_bound_rejects_above_fifty_percent():
    gate = g.check_memory_bound("64Mi", "97Mi", 50)
    assert not gate.ok and "50%" in gate.reason


def test_memory_bound_handles_gi():
    assert g.check_memory_bound("1Gi", "1536Mi", 50).ok
    assert not g.check_memory_bound("1Gi", "2Gi", 50).ok


def test_memory_bound_rejects_unparseable():
    assert not g.check_memory_bound("64Mi", "abc", 50).ok


def test_probe_bound():
    assert g.check_probe_bound("1", "2", 2).ok
    assert not g.check_probe_bound("1", "3", 2).ok
    assert not g.check_probe_bound("1", "x", 2).ok


def test_change_path_must_be_allowed():
    assert not g.check_change({"path": "/spec/replicas", "value": "5"}, "2").ok


def test_change_equal_to_current_is_noop():
    gate = g.check_change({"path": "/spec/template/spec/containers/0/image", "value": "nginx:1"}, "nginx:1")
    assert not gate.ok and "no-op" in gate.reason


def test_namespace_reads_anywhere_changes_need_allow_list_and_no_forbidden_label():
    assert g.check_namespace("payments", {"env": "prod"}, ["staging"], {"env": "prod"}, apply=False).ok
    assert not g.check_namespace("payments", {"env": "prod"}, ["payments"], {"env": "prod"}, apply=True).ok
    assert not g.check_namespace("staging", {"env": "prod"}, ["staging"], {"env": "prod"}, apply=True).ok
    assert g.check_namespace("staging", {"env": "staging"}, ["staging"], {"env": "prod"}, apply=True).ok


def test_fault_class_enum():
    assert g.check_fault_class("OOMKilled").ok
    assert not g.check_fault_class("Chaos").ok
