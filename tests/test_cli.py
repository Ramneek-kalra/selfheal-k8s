import pytest

from selfheal import cli
from selfheal.config import Config, load_config


def test_version_flag(capsys):
    with pytest.raises(SystemExit):
        cli.main(["--version"])
    assert "selfheal-k8s" in capsys.readouterr().out


def test_lab_list_prints_faults(capsys):
    assert cli.main(["lab", "list"]) == 0
    out = capsys.readouterr().out
    assert "F01" in out and "F07" in out


def test_config_unknown_key_rejected(tmp_path):
    p = tmp_path / "selfheal.yaml"
    p.write_text("not_a_real_key: 1\n")
    with pytest.raises(ValueError):
        load_config(str(p))


def test_config_unknown_provider_rejected(tmp_path, monkeypatch):
    monkeypatch.setenv("SELFHEAL_PROVIDER", "nope")
    with pytest.raises(ValueError):
        load_config(str(tmp_path / "missing.yaml"))


def test_default_models_resolve():
    assert Config(provider="openai").resolved_model
    assert Config(provider="anthropic").resolved_model


def test_api_keys_not_read_from_config(tmp_path):
    p = tmp_path / "selfheal.yaml"
    p.write_text("openai_api_key: sk-xxx\n")
    with pytest.raises(ValueError):
        load_config(str(p))
