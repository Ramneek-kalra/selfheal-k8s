"""Configuration: defaults, an optional selfheal.yaml, and environment overrides.

API keys are read only from environment variables (OPENAI_API_KEY or
ANTHROPIC_API_KEY). They are never stored in configuration files.
"""
from __future__ import annotations

import os
from dataclasses import dataclass, field
from typing import Optional

import yaml

DEFAULT_MODELS = {
    "openai": "gpt-6.3-astra",
    "anthropic": "claude-sonnet-5-5",
}


@dataclass
class Config:
    provider: str = "openai"
    model: Optional[str] = None
    # Namespaces the tool may change. Anything else is refused for --apply.
    allowed_namespaces: list = field(default_factory=lambda: ["staging"])
    # Namespaces with these labels are never changed, even if allow-listed.
    forbidden_labels: dict = field(default_factory=lambda: {"env": "prod"})
    max_memory_increase_pct: int = 50
    max_probe_multiplier: int = 2
    rollout_timeout_seconds: int = 300
    stability_window_seconds: int = 60
    kill_switch_path: str = ".selfheal/HALT"
    audit_dir: str = ".selfheal/runs"

    @property
    def resolved_model(self) -> str:
        return self.model or DEFAULT_MODELS[self.provider]


def load_config(path: Optional[str] = None) -> Config:
    """Load defaults, then selfheal.yaml if present, then environment overrides."""
    cfg = Config()
    candidate = path or "selfheal.yaml"
    if os.path.exists(candidate):
        with open(candidate) as f:
            data = yaml.safe_load(f) or {}
        for key, value in data.items():
            if not hasattr(cfg, key):
                raise ValueError(f"unknown config key in {candidate}: {key}")
            setattr(cfg, key, value)
    if os.environ.get("SELFHEAL_PROVIDER"):
        cfg.provider = os.environ["SELFHEAL_PROVIDER"]
    if os.environ.get("SELFHEAL_MODEL"):
        cfg.model = os.environ["SELFHEAL_MODEL"]
    if cfg.provider not in DEFAULT_MODELS:
        raise ValueError(f"unknown provider '{cfg.provider}' (use openai or anthropic)")
    return cfg
