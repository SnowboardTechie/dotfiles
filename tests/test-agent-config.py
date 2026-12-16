#!/usr/bin/env python3
"""dot-agents/agent-config.json loads, validates strictly and resolves through symlinks and overrides."""

from __future__ import annotations

import copy
import json
import os
import re
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
LIB = REPO_ROOT / "dot-agents" / "lib"
CONFIG = REPO_ROOT / "dot-agents" / "agent-config.json"
sys.path.insert(0, str(LIB))
import agent_config  # noqa: E402


class AgentConfigTests(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.tmp = Path(self._tmp.name).resolve()
        self.real = json.loads(CONFIG.read_text(encoding="utf-8"))

    def tearDown(self) -> None:
        self._tmp.cleanup()

    def write(self, data: object, name: str = "config.json") -> Path:
        path = self.tmp / name
        path.write_text(data if isinstance(data, str) else json.dumps(data), encoding="utf-8")
        return path

    def assert_rejected(self, mutate, message: str) -> None:
        data = copy.deepcopy(self.real)
        mutate(data)
        with self.assertRaisesRegex(ValueError, message):
            agent_config.load_agent_config(self.write(data))

    def test_real_config_loads_with_every_role(self) -> None:
        config = agent_config.load_agent_config(env={})
        self.assertEqual(config["schema_version"], 1)
        self.assertEqual(agent_config.get_primary_harness(config), "agy")
        self.assertEqual(
            agent_config.get_implementer(config),
            {
                "harness": "pi",
                "model": "claude-code/claude-opus-5-5",
                "thinking": "medium",
                "requires_claude_capacity": True,
            },
        )
        reviewers = agent_config.get_reviewers(config)
        self.assertEqual(sorted(reviewers), ["neon", "opus"])
        self.assertEqual(
            reviewers["opus"],
            {
                "harness": "pi",
                "surface": "rex",
                "model": "claude-code/claude-opus-5-5",
                "thinking": "high",
                "model_match": "claude-opus",
                "requires_claude_capacity": True,
            },
        )
        self.assertEqual(
            reviewers["neon"],
            {
                "harness": "agy",
                "surface": "headless",
                "model": "gemini-4-neon-high",
                "thinking": "high",
                "mode": "auto",
                "model_match": "gemini-4-neon",
                "requires_claude_capacity": False,
            },
        )
        self.assertEqual(
            agent_config.get_namer(config),
            {"provider": "ollama", "url": "http://127.0.0.1:11434", "model": "qwen4-35b-a3b-obliterated:mxfp8"},
        )
        self.assertEqual(agent_config.get_classifier(config), {"provider": "typesafe", "model": "jev-latest"})

    def test_helpers_load_when_no_config_is_given(self) -> None:
        self.assertEqual(agent_config.get_primary_harness(env={}), "agy")
        self.assertIn("opus", agent_config.get_reviewers(env={}))
        self.assertEqual(agent_config.get_implementer(env={})["harness"], "pi")

    def test_default_path_is_beside_the_lib_directory(self) -> None:
        self.assertEqual(agent_config.default_config_path({}), CONFIG)

    def test_environment_override(self) -> None:
        data = copy.deepcopy(self.real)
        data["primary_harness"] = "pi"
        path = self.write(data)
        env = {"AGENT_CONFIG_PATH": str(path)}
        self.assertEqual(agent_config.default_config_path(env), path)
        self.assertEqual(agent_config.get_primary_harness(env=env), "pi")

    def test_empty_environment_override_is_ignored(self) -> None:
        self.assertEqual(agent_config.default_config_path({"AGENT_CONFIG_PATH": ""}), CONFIG)

    def test_explicit_path_wins_over_environment(self) -> None:
        data = copy.deepcopy(self.real)
        data["primary_harness"] = "hermes"
        explicit = self.write(data)
        env = {"AGENT_CONFIG_PATH": str(self.tmp / "missing.json")}
        self.assertEqual(agent_config.load_agent_config(explicit, env=env)["primary_harness"], "hermes")

    def test_symlinked_module_still_finds_repository_config(self) -> None:
        linked = self.tmp / "elsewhere" / "lib"
        linked.mkdir(parents=True)
        (linked / "agent_config.py").symlink_to(LIB / "agent_config.py")
        code = "import agent_config; print(agent_config.default_config_path({}))"
        result = subprocess.run(
            [sys.executable, "-c", code],
            cwd=linked,
            env={**os.environ, "PYTHONPATH": str(linked)},
            capture_output=True,
            text=True,
            check=True,
        )
        self.assertEqual(result.stdout.strip(), str(CONFIG))

    def test_cli_prints_validated_config(self) -> None:
        env = {k: v for k, v in os.environ.items() if k != "AGENT_CONFIG_PATH"}
        result = subprocess.run(
            [sys.executable, str(LIB / "agent_config.py")], env=env, capture_output=True, text=True
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(json.loads(result.stdout), self.real)

    def test_cli_reports_errors(self) -> None:
        bad = self.write("{not json")
        result = subprocess.run(
            [sys.executable, str(LIB / "agent_config.py")],
            env={**os.environ, "AGENT_CONFIG_PATH": str(bad)},
            capture_output=True,
            text=True,
        )
        self.assertEqual(result.returncode, 1)
        self.assertEqual(result.stdout, "")
        self.assertIn("not valid JSON", result.stderr)

    def test_missing_file(self) -> None:
        with self.assertRaisesRegex(ValueError, "not found"):
            agent_config.load_agent_config(self.tmp / "missing.json")
        with self.assertRaisesRegex(ValueError, "not found"):
            agent_config.load_agent_config(env={"AGENT_CONFIG_PATH": str(self.tmp / "missing.json")})

    def test_invalid_json(self) -> None:
        with self.assertRaisesRegex(ValueError, "not valid JSON"):
            agent_config.load_agent_config(self.write("{"))

    def test_bad_schema_version(self) -> None:
        self.assert_rejected(lambda d: d.update(schema_version=2), "schema_version")
        self.assert_rejected(lambda d: d.update(schema_version=True), "schema_version")
        self.assert_rejected(lambda d: d.pop("schema_version"), "schema_version")

    def test_unknown_harness(self) -> None:
        self.assert_rejected(lambda d: d.update(primary_harness="codex"), "primary_harness")
        self.assert_rejected(lambda d: d["roles"]["implementer"].update(harness="cursor"), "implementer.harness")
        self.assert_rejected(lambda d: d["roles"]["reviewers"]["opus"].update(harness=""), "opus.harness")

    def test_unknown_surface(self) -> None:
        self.assert_rejected(lambda d: d["roles"]["reviewers"]["neon"].update(surface="tmux"), "neon.surface")
        self.assert_rejected(lambda d: d["roles"]["reviewers"]["opus"].pop("surface"), "opus.surface")

    def test_missing_required_fields(self) -> None:
        self.assert_rejected(lambda d: d.pop("roles"), "roles must be an object")
        self.assert_rejected(lambda d: d["roles"].pop("implementer"), "roles.implementer")
        self.assert_rejected(lambda d: d["roles"].update(reviewers={}), "at least one reviewer")
        self.assert_rejected(lambda d: d["roles"].pop("namer"), "roles.namer")
        self.assert_rejected(lambda d: d["roles"]["namer"].pop("url"), "namer.url")
        self.assert_rejected(lambda d: d["roles"].pop("classifier"), "roles.classifier")
        self.assert_rejected(
            lambda d: d["roles"]["reviewers"]["opus"].pop("requires_claude_capacity"), "requires_claude_capacity"
        )
        self.assert_rejected(
            lambda d: d["roles"]["implementer"].update(requires_claude_capacity="yes"), "requires_claude_capacity"
        )
        self.assert_rejected(lambda d: d["roles"]["reviewers"]["neon"].update(mode=""), "neon.mode")

    def test_empty_model_strings(self) -> None:
        self.assert_rejected(lambda d: d["roles"]["implementer"].update(model=""), "implementer.model")
        self.assert_rejected(lambda d: d["roles"]["reviewers"]["opus"].update(model="  "), "opus.model")
        self.assert_rejected(lambda d: d["roles"]["reviewers"]["neon"].update(model_match=""), "neon.model_match")
        self.assert_rejected(lambda d: d["roles"]["classifier"].update(model=""), "classifier.model")

    def test_unknown_keys_are_rejected(self) -> None:
        self.assert_rejected(lambda d: d.update(extra=1), "agent config has unknown keys: extra")
        self.assert_rejected(lambda d: d["roles"].update(planner={}), "roles has unknown keys: planner")
        self.assert_rejected(lambda d: d["roles"]["implementer"].update(surface="rex"), "implementer has unknown keys")
        self.assert_rejected(lambda d: d["roles"]["reviewers"]["neon"].update(mdoe="auto"), "neon has unknown keys: mdoe")
        self.assert_rejected(lambda d: d["roles"]["namer"].update(keep_alive="1m"), "namer has unknown keys")
        self.assert_rejected(lambda d: d["roles"]["classifier"].update(url="x"), "classifier has unknown keys")

    def test_empty_reviewer_names_are_rejected(self) -> None:
        for name in ("", "   "):
            self.assert_rejected(
                lambda d, n=name: d["roles"]["reviewers"].update({n: d["roles"]["reviewers"]["opus"]}),
                "reviewers names must be non-empty",
            )

    def test_home_is_expanded_in_override_and_explicit_path(self) -> None:
        home = self.tmp / "home"
        (home / "cfg").mkdir(parents=True)
        data = copy.deepcopy(self.real)
        data["primary_harness"] = "claude"
        (home / "cfg" / "agent.json").write_text(json.dumps(data), encoding="utf-8")
        env = {"HOME": str(home), "AGENT_CONFIG_PATH": "~/cfg/agent.json"}
        self.assertEqual(agent_config.default_config_path(env), home / "cfg" / "agent.json")
        self.assertEqual(agent_config.get_primary_harness(env=env), "claude")
        self.assertEqual(
            agent_config.load_agent_config("~/cfg/agent.json", env={"HOME": str(home)})["primary_harness"], "claude"
        )

    def test_relative_override_is_made_absolute(self) -> None:
        path = agent_config.default_config_path({"AGENT_CONFIG_PATH": "cfg/agent.json"})
        self.assertTrue(path.is_absolute())
        self.assertEqual(path, Path.cwd() / "cfg" / "agent.json")

    def test_non_utf8_file_is_a_value_error(self) -> None:
        text = json.dumps(self.real).replace('"jev-latest"', '"jev-@"')
        path = self.tmp / "latin1.json"
        path.write_bytes(text.encode("utf-8").replace(b"jev-@", b"jev-\xff"))
        self.assertIn(b"jev-\xff", path.read_bytes())
        with self.assertRaisesRegex(ValueError, re.escape(f"agent config unreadable: {path}: ")):
            agent_config.load_agent_config(path)

    def test_utf8_bom_is_rejected(self) -> None:
        path = self.tmp / "bom.json"
        path.write_bytes(b"\xef\xbb\xbf" + json.dumps(self.real).encode("utf-8"))
        with self.assertRaisesRegex(ValueError, re.escape(f"agent config is not valid JSON: {path}: ")):
            agent_config.load_agent_config(path)

    def test_helpers_validate_a_passed_config(self) -> None:
        data = copy.deepcopy(self.real)
        data["roles"]["reviewers"]["opus"]["surface"] = "tab"
        with self.assertRaisesRegex(ValueError, "surface"):
            agent_config.get_reviewers(data)


if __name__ == "__main__":
    unittest.main()
