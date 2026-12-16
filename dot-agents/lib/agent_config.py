#!/usr/bin/env python3
"""Load and validate dot-agents/agent-config.json, the one place that names harnesses, models and providers.

The file is found beside this module's real directory (so a symlinked copy still finds it), unless
AGENT_CONFIG_PATH or an explicit path names another. A missing or malformed file raises ValueError:
there is no built-in fallback, so a switch of harness, model or provider is an edit to the JSON alone.

Run as a script to print the validated configuration (exit 0) or the error (stderr, exit 1).
"""

from __future__ import annotations

import json
import os
import sys
from collections.abc import Mapping
from pathlib import Path
from typing import Any

SCHEMA_VERSION = 1
HARNESSES = ("agy", "pi", "hermes", "claude", "opencode")
SURFACES = ("rex", "headless")
ENV_VAR = "AGENT_CONFIG_PATH"
REVIEWER_KEYS = ("harness", "surface", "model", "thinking", "mode", "model_match", "requires_claude_capacity")


def _expand_home(path: str | os.PathLike[str], env: Mapping[str, str]) -> Path:
    """Expand a leading ~ from env's HOME and make the path absolute without following links (as agent-config.ts does)."""
    text = os.fspath(path)
    if text == "~" or text.startswith("~/"):
        text = (env.get("HOME") or str(Path.home())) + text[1:]
    return Path(os.path.abspath(text))


def default_config_path(env: Mapping[str, str] | None = None) -> Path:
    env = os.environ if env is None else env
    override = env.get(ENV_VAR)
    if override:
        return _expand_home(override, env)
    return Path(__file__).resolve().parents[1] / "agent-config.json"


def _object(value: Any, where: str) -> dict[str, Any]:
    if not isinstance(value, dict):
        raise ValueError(f"{where} must be an object")
    return value


def _string(obj: dict[str, Any], key: str, where: str) -> str:
    value = obj.get(key)
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"{where}.{key} must be a non-empty string")
    return value


def _bool(obj: dict[str, Any], key: str, where: str) -> bool:
    value = obj.get(key)
    if not isinstance(value, bool):
        raise ValueError(f"{where}.{key} must be true or false")
    return value


def _one_of(obj: dict[str, Any], key: str, where: str, allowed: tuple[str, ...]) -> str:
    value = obj.get(key)
    if not isinstance(value, str) or value not in allowed:
        raise ValueError(f"{where}.{key} must be one of {', '.join(allowed)}; got {value!r}")
    return value


def _keys(obj: dict[str, Any], allowed: tuple[str, ...], where: str) -> None:
    unknown = sorted(str(key) for key in obj if key not in allowed)
    if unknown:
        raise ValueError(f"{where} has unknown keys: {', '.join(unknown)}")


def validate_agent_config(config: Any) -> dict[str, Any]:
    """Raise ValueError unless config has the agent-config.json shape; return it unchanged."""
    config = _object(config, "agent config")
    _keys(config, ("schema_version", "primary_harness", "roles"), "agent config")
    version = config.get("schema_version")
    if isinstance(version, bool) or version != SCHEMA_VERSION:
        raise ValueError(f"schema_version must be {SCHEMA_VERSION}; got {version!r}")
    _one_of(config, "primary_harness", "agent config", HARNESSES)
    roles = _object(config.get("roles"), "roles")
    _keys(roles, ("implementer", "reviewers", "namer", "classifier"), "roles")

    implementer = _object(roles.get("implementer"), "roles.implementer")
    _keys(implementer, ("harness", "model", "thinking", "requires_claude_capacity"), "roles.implementer")
    _one_of(implementer, "harness", "roles.implementer", HARNESSES)
    _string(implementer, "model", "roles.implementer")
    _string(implementer, "thinking", "roles.implementer")
    _bool(implementer, "requires_claude_capacity", "roles.implementer")

    reviewers = _object(roles.get("reviewers"), "roles.reviewers")
    if not reviewers:
        raise ValueError("roles.reviewers must name at least one reviewer")
    for name, reviewer in reviewers.items():
        if not isinstance(name, str) or not name.strip():
            raise ValueError(f"roles.reviewers names must be non-empty strings; got {name!r}")
        where = f"roles.reviewers.{name}"
        reviewer = _object(reviewer, where)
        _keys(reviewer, REVIEWER_KEYS, where)
        _one_of(reviewer, "harness", where, HARNESSES)
        _one_of(reviewer, "surface", where, SURFACES)
        _string(reviewer, "model", where)
        _string(reviewer, "thinking", where)
        _string(reviewer, "model_match", where)
        _bool(reviewer, "requires_claude_capacity", where)
        if "mode" in reviewer:
            _string(reviewer, "mode", where)

    namer = _object(roles.get("namer"), "roles.namer")
    _keys(namer, ("provider", "url", "model"), "roles.namer")
    for key in ("provider", "url", "model"):
        _string(namer, key, "roles.namer")

    classifier = _object(roles.get("classifier"), "roles.classifier")
    _keys(classifier, ("provider", "model"), "roles.classifier")
    for key in ("provider", "model"):
        _string(classifier, key, "roles.classifier")
    return config


def load_agent_config(path: str | os.PathLike[str] | None = None, env: Mapping[str, str] | None = None) -> dict[str, Any]:
    env = os.environ if env is None else env
    config_path = _expand_home(path, env) if path is not None else default_config_path(env)
    try:
        text = config_path.read_text(encoding="utf-8")
    except FileNotFoundError:
        raise ValueError(f"agent config not found: {config_path}") from None
    except UnicodeDecodeError as exc:
        raise ValueError(f"agent config unreadable: {config_path}: {exc}") from None
    except OSError as exc:
        raise ValueError(f"agent config unreadable: {config_path}: {exc}") from None
    try:
        config = json.loads(text)
    except json.JSONDecodeError as exc:
        raise ValueError(f"agent config is not valid JSON: {config_path}: {exc}") from None
    try:
        return validate_agent_config(config)
    except ValueError as exc:
        raise ValueError(f"{config_path}: {exc}") from None


def _config(config: dict[str, Any] | None, env: Mapping[str, str] | None) -> dict[str, Any]:
    return load_agent_config(env=env) if config is None else validate_agent_config(config)


def get_primary_harness(config: dict[str, Any] | None = None, env: Mapping[str, str] | None = None) -> str:
    return _config(config, env)["primary_harness"]


def get_reviewers(config: dict[str, Any] | None = None, env: Mapping[str, str] | None = None) -> dict[str, dict[str, Any]]:
    return _config(config, env)["roles"]["reviewers"]


def get_implementer(config: dict[str, Any] | None = None, env: Mapping[str, str] | None = None) -> dict[str, Any]:
    return _config(config, env)["roles"]["implementer"]


def get_namer(config: dict[str, Any] | None = None, env: Mapping[str, str] | None = None) -> dict[str, Any]:
    return _config(config, env)["roles"]["namer"]


def get_classifier(config: dict[str, Any] | None = None, env: Mapping[str, str] | None = None) -> dict[str, Any]:
    return _config(config, env)["roles"]["classifier"]


def main(argv: list[str] | None = None) -> int:
    argv = sys.argv[1:] if argv is None else argv
    if len(argv) > 1:
        print("usage: agent_config.py [PATH]", file=sys.stderr)
        return 2
    try:
        config = load_agent_config(argv[0] if argv else None)
    except ValueError as exc:
        print(f"agent_config: {exc}", file=sys.stderr)
        return 1
    print(json.dumps(config, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
