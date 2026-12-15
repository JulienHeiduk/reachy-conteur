"""Chargement de la configuration (valeurs par défaut + fichier YAML de l'utilisateur)."""

from __future__ import annotations

import copy
from importlib import resources
from pathlib import Path
from typing import Any

import yaml


def _deep_merge(base: dict, override: dict) -> dict:
    out = copy.deepcopy(base)
    for k, v in (override or {}).items():
        if isinstance(v, dict) and isinstance(out.get(k), dict):
            out[k] = _deep_merge(out[k], v)
        else:
            out[k] = copy.deepcopy(v)
    return out


def default_config() -> dict[str, Any]:
    text = resources.files("reachy_conteur").joinpath("default_config.yaml").read_text(encoding="utf-8")
    return yaml.safe_load(text)


def load_config(path: str | Path | None = None) -> dict[str, Any]:
    cfg = default_config()
    candidates = [Path(path)] if path else [Path("config.yaml")]
    for p in candidates:
        if p.exists():
            user = yaml.safe_load(p.read_text(encoding="utf-8")) or {}
            cfg = _deep_merge(cfg, user)
            cfg["_path"] = str(p)
            break
    return cfg
