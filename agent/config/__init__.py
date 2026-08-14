# -*- coding: utf-8 -*-
"""Config module: environment settings + YAML-based rule/row configuration.

Re-exports all names from _env (the original config.py) for backward compatibility.
Provides get_config() to load rules_config.yaml with module-level caching.
"""
from __future__ import annotations
from pathlib import Path
from typing import Any, Dict

import yaml

# Re-export everything from the original config module
from agent.config._env import *  # noqa: F401, F403, E402

_CONFIG_DIR = Path(__file__).resolve().parent
_YAML_PATH = _CONFIG_DIR / "rules_config.yaml"

_config_cache: Dict[str, Any] | None = None


def _load_yaml() -> Dict[str, Any]:
    with open(_YAML_PATH, "r", encoding="utf-8") as fh:
        return yaml.safe_load(fh)


class _Config:
    """Dot-accessible wrapper around a dict, with .get() support for nested dicts."""

    def __init__(self, data: Dict[str, Any]):
        object.__setattr__(self, "_data", data)

    def __getattr__(self, name: str) -> Any:
        d = object.__getattribute__(self, "_data")
        if name in d:
            val = d[name]
            if isinstance(val, dict):
                return _Config(val)
            return val
        raise AttributeError(f"Config key not found: {name}")

    def __getitem__(self, key: str) -> Any:
        d = object.__getattribute__(self, "_data")
        val = d[key]
        if isinstance(val, dict):
            return _Config(val)
        return val

    def __setitem__(self, key: str, value: Any) -> None:
        d = object.__getattribute__(self, "_data")
        d[key] = value

    def __contains__(self, key: str) -> bool:
        return key in object.__getattribute__(self, "_data")

    def get(self, key: str, default: Any = None) -> Any:
        d = object.__getattribute__(self, "_data")
        return d.get(key, default)

    def items(self):
        d = object.__getattribute__(self, "_data")
        return d.items()

    def values(self):
        d = object.__getattribute__(self, "_data")
        return d.values()

    def keys(self):
        d = object.__getattribute__(self, "_data")
        return d.keys()

    def __len__(self) -> int:
        d = object.__getattribute__(self, "_data")
        return len(d)

    def __iter__(self):
        d = object.__getattribute__(self, "_data")
        return iter(d)

    def __repr__(self) -> str:
        d = object.__getattribute__(self, "_data")
        return f"_Config({d!r})"


def get_config(reload: bool = False) -> _Config:
    """Return the cached YAML config as a dot-accessible object.

    Usage:
        cfg = get_config()
        row_income = cfg.rows['收入']
        int_rate = cfg.internal_rates.get('瑜伽-杨淇', cfg.internal_rates.get('default', 5))
    """
    global _config_cache
    if _config_cache is None or reload:
        _config_cache = _load_yaml()
    return _Config(_config_cache)
