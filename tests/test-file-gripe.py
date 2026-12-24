#!/usr/bin/env python3
"""Tests for the file-gripe command, run as agents run it, through dot-agents/bin/file-gripe.

Offline: FILE_GRIPE_GIT, FILE_GRIPE_TEA and FILE_GRIPE_GH point at one fake that
logs each call and answers from a small in-memory forge.
"""

import json
import os
import subprocess
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
COMMAND = ROOT / "dot-agents" / "bin" / "file-gripe"
FORGEJO = "ssh://forgejo@git.snowboardtechie.com/bryan/{}.git"
GITHUB = "git@github.com:SnowboardTechie/{}.git"
GRIPE = {
    "title": "The label test is flaky",
    "happened": "It failed twice.",
    "repro": "Run `npm test` ten times.",
    "cost": "Fifteen minutes.",
}

# Reads its state from $FAKE_STATE and appends each call to $FAKE_LOG.
FAKE = r'''#!/usr/bin/env python3
import json, os, sys
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

tool, args = Path(sys.argv[0]).name, sys.argv[1:]
state = json.loads(Path(os.environ["FAKE_STATE"]).read_text())
payload = sys.stdin.read() if tool != "git" else ""
with open(os.environ["FAKE_LOG"], "a") as log:
    log.write(json.dumps({"tool": tool, "args": args, "payload": json.loads(payload) if payload else None}) + "\n")
if tool == "git":
    if not state.get("origin"):
        sys.exit("error: No such remote 'origin'")
    print(state["origin"])
    sys.exit(0)

def http_error(message):
    print(json.dumps({"message": message}))
    if tool == "gh":  # tea exits 0 on an HTTP error
        sys.exit("gh: " + message)
    sys.exit(0)

url = urlsplit(args[-1])
_, owner, name, *rest = url.path.strip("/").split("/")
post = args[args.index("--method") + 1] == "POST"
if "/".join(rest) in state.get("broken", []):
    http_error("broken")
if not rest:
    print(json.dumps({"private": state["private"], "full_name": state.get("full_name", owner + "/" + name)}))
elif rest == ["labels"] and post:
    print(json.dumps({"id": 99, "name": json.loads(payload)["name"]}))
elif rest == ["labels"]:
    page, size = int(parse_qs(url.query)["page"][0]), 2  # smaller than asked for, as a server's cap may be
    names = state["labels"][(page - 1) * size:page * size]
    print(json.dumps([{"id": 10 + state["labels"].index(n), "name": n} for n in names]))
elif rest == ["issues"] and post:
    host = "github.com" if tool == "gh" else "git.snowboardtechie.com"
    print(json.dumps({"number": 7, "html_url": f"https://{host}/{owner}/{name}/issues/7",
                      "labels": [{"name": n} for n in state.get("applied", ["agent-gripe"])]}))
else:
    http_error("unexpected call")
'''


class FileGripe(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(tmp.name)
        for tool in ("git", "tea", "gh"):
            fake = self.tmp / tool
            fake.write_text(FAKE)
            fake.chmod(0o755)
        self.state = {"origin": FORGEJO.format("nix-configs"), "private": True, "labels": ["bug", "agent-gripe"]}

    def run_command(self, *args, stdin="", **env):
        (self.tmp / "state.json").write_text(json.dumps(self.state))
        self.log = self.tmp / "calls.jsonl"
        self.log.write_text("")
        env = {
            **os.environ,
            "FAKE_STATE": str(self.tmp / "state.json"),
            "FAKE_LOG": str(self.log),
            **{f"FILE_GRIPE_{tool.upper()}": str(self.tmp / tool) for tool in ("git", "tea", "gh")},
            **env,
        }
        return subprocess.run([str(COMMAND), *args], input=stdin, capture_output=True, text=True, env=env)

    def file(self, *args, **gripe):
        parts = {**GRIPE, **gripe}
        return self.run_command(*args, *(word for key, value in parts.items() for word in (f"--{key}", value)))

    def calls(self, tool=None):
        calls = [json.loads(line) for line in self.log.read_text().splitlines()]
        return [c for c in calls if (c["tool"] == tool if tool else c["tool"] != "git")]

    def posts(self):
        return [(c["args"][-1].strip("/"), c["payload"]) for c in self.calls() if c["payload"] is not None]

    def assert_refused(self, result, *said):
        self.assertEqual(result.returncode, 2, result.stdout + result.stderr)
        self.assertEqual(result.stdout, "")
        for text in said:
            self.assertIn(text, result.stderr)
        self.assertEqual(self.posts(), [])

    # --- Which repositories ----------------------------------------------

    def test_disallowed_origins_are_refused_without_network(self):
        for origin in (
            "https://github.com/HHS/simpler-grants-gov.git",
            "git@github.com:common-grants/cg-grants-gov.git",
            "git@github.com:agilesix/site.git",
            "https://github.com/cursor/plugins",
            "https://git.snowboardtechie.com/someone/repo",
            "https://git.snowboardtechie.com/SnowboardTechie/repo",
            "https://github.com/bryan/repo",
            "https://codeberg.org/bryan/repo",
            "https://github.com.evil.example/SnowboardTechie/repo",
            "https://github.com@evil.example/SnowboardTechie/repo",
            "https://github.com:8443/SnowboardTechie/repo",
            "https://github.com:x/SnowboardTechie/repo",
            "http://github.com/SnowboardTechie/repo",
            "https://github.com/SnowboardTechie/repo/issues",
            "https://github.com/SnowboardTechie/..",
            "https://github.com/SnowboardTechie/repo?x=1",
            "https://github.com/SnowboardTechie/",
            "git@github.com:HHS/x:SnowboardTechie/repo",
            "/Users/someone/repo",
            "",
        ):
            with self.subTest(origin=origin):
                self.assert_refused(self.file("--origin", origin), "refused")
                self.assertEqual(self.calls(), [])
                self.state["origin"] = origin
                self.assert_refused(self.file(), "refused")
                self.assertEqual(self.calls(), [])

    def test_refusal_does_not_echo_a_credential_in_the_origin(self):
        result = self.file("--origin", "https://user:hunter2@github.com/HHS/repo")
        self.assert_refused(result)
        self.assertNotIn("hunter2", result.stderr)

    def test_allowed_origin_spellings(self):
        for origin, slug in (
            ("ssh://forgejo@git.snowboardtechie.com/bryan/nix-configs.git", "bryan/nix-configs"),
            ("ssh://forgejo@git.snowboardtechie.com:5518/bryan/nix-configs.git", "bryan/nix-configs"),
            ("https://git.snowboardtechie.com:5518/bryan/nix-configs", "bryan/nix-configs"),
            ("forgejo@git.snowboardtechie.com:bryan/nix-configs.git", "bryan/nix-configs"),
            ("https://github.com/SnowboardTechie/kit.js.git", "SnowboardTechie/kit.js"),
            ("https://github.com/snowboardtechie/kit/", "SnowboardTechie/kit"),
            ("ssh://git@github.com/SnowboardTechie/kit.git", "SnowboardTechie/kit"),
            ("git@github.com:SnowboardTechie/kit.git", "SnowboardTechie/kit"),
        ):
            with self.subTest(origin=origin):
                result = self.file("--dry-run", "--json", "--origin", origin)
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertEqual(json.loads(result.stdout)["repository"], slug)

    def test_directory_without_an_origin_is_refused(self):
        self.state["origin"] = None
        self.assert_refused(self.file(), "'origin' remote")
        self.assertEqual(self.calls(), [])

    def test_real_git_outside_a_repository_is_refused(self):
        plain = self.tmp / "plain"
        plain.mkdir()
        result = self.run_command("--repo", str(plain), "--input-json", "-", stdin=json.dumps(GRIPE),
                                  FILE_GRIPE_GIT="", GIT_CEILING_DIRECTORIES=str(self.tmp))
        self.assert_refused(result, "'origin' remote")

    def test_repo_option_names_the_checkout(self):
        self.file("--repo", "/some/checkout")
        self.assertEqual(self.calls("git")[0]["args"], ["-C", "/some/checkout", "remote", "get-url", "origin"])

    def test_dotfiles_and_pi_bots_route_to_the_workspace(self):
        for name in ("dotfiles", "pi-bots"):
            with self.subTest(name=name):
                self.state["origin"] = FORGEJO.format(name)
                self.assertEqual(self.file().returncode, 0)
                path, payload = self.posts()[-1]
                self.assertEqual(path, "repos/bryan/dotfiles-workspace/issues")
                self.assertTrue(payload["body"].startswith(
                    f"<!-- agent-gripe: v1 -->\nImplementation repository: bryan/{name}\n\n## What happened\n"))
                self.assertFalse([c for c in self.calls() if f"bryan/{name}/" in c["args"][-1] + "/"])

    def test_github_dotfiles_is_not_routed(self):
        result = self.file("--dry-run", "--json", "--origin", GITHUB.format("dotfiles"))
        self.assertEqual(json.loads(result.stdout)["repository"], "SnowboardTechie/dotfiles")

    # --- Filing -----------------------------------------------------------

    def test_forgejo_issue_uses_the_existing_label(self):
        self.state["labels"] = ["bug", "docs", "agent-gripe"]  # on the second page
        result = self.file()
        self.assertEqual((result.returncode, result.stderr), (0, ""))
        self.assertEqual(result.stdout, "https://git.snowboardtechie.com/bryan/nix-configs/issues/7\n")
        self.assertEqual(self.posts(), [("repos/bryan/nix-configs/issues", {
            "title": GRIPE["title"],
            "body": "<!-- agent-gripe: v1 -->\n\n## What happened\n\nIt failed twice.\n\n"
                    "## How to reproduce\n\nRun `npm test` ten times.\n\n## Cost\n\nFifteen minutes.\n",
            "labels": [12],
        })])
        self.assertEqual(self.calls("gh"), [])
        for call in self.calls("tea"):
            self.assertEqual(call["args"][:3], ["api", "--login", "git.snowboardtechie.com"])

    def test_forgejo_label_is_created_when_missing(self):
        self.state["labels"] = ["bug", "docs", "agent-gripes"]
        self.assertEqual(self.file().returncode, 0)
        label, issue = self.posts()
        self.assertEqual(label, ("repos/bryan/nix-configs/labels", {
            "name": "agent-gripe", "color": "#d97706",
            "description": "Agent-filed friction encountered during a task"}))
        self.assertEqual(issue[1]["labels"], [99])

    def test_github_issue_uses_the_existing_label(self):
        self.state |= {"origin": GITHUB.format("kit"), "private": False}
        result = self.file()
        self.assertEqual(result.stdout, "https://github.com/SnowboardTechie/kit/issues/7\n", result.stderr)
        self.assertEqual([path for path, _ in self.posts()], ["repos/SnowboardTechie/kit/issues"])
        self.assertEqual(self.posts()[0][1]["labels"], ["agent-gripe"])
        self.assertEqual(self.calls("tea"), [])
        for call in self.calls("gh"):
            self.assertEqual(call["args"][:3], ["api", "--hostname", "github.com"])

    def test_github_label_is_created_when_missing(self):
        self.state |= {"origin": GITHUB.format("kit"), "private": False, "labels": []}
        self.assertEqual(self.file().returncode, 0)
        path, label = self.posts()[0]
        self.assertEqual((path, label["name"], label["color"]),
                         ("repos/SnowboardTechie/kit/labels", "agent-gripe", "d97706"))

    def test_github_label_names_ignore_case(self):
        self.state |= {"origin": GITHUB.format("kit"), "labels": ["Agent-Gripe"], "applied": ["Agent-Gripe"]}
        result = self.file()
        self.assertEqual((result.returncode, result.stderr), (0, ""))
        self.assertEqual(len(self.posts()), 1)

    def test_json_result(self):
        result = json.loads(self.file("--json").stdout)
        self.assertEqual((result["url"], result["number"], result["dry_run"]),
                         ("https://git.snowboardtechie.com/bryan/nix-configs/issues/7", 7, False))

    def test_an_issue_that_lost_its_label_is_reported_as_filed(self):
        self.state["applied"] = []
        result = self.file()
        self.assertEqual(result.returncode, 0)
        self.assertIn("/issues/7", result.stdout)
        self.assertIn("without the agent-gripe label", result.stderr)

    def test_forge_errors_exit_1(self):
        for origin in (FORGEJO.format("nix-configs"), GITHUB.format("kit")):
            for path, posts in (("", 0), ("labels", 0), ("issues", 1)):
                with self.subTest(origin=origin, path=path):
                    self.state |= {"origin": origin, "broken": [path]}
                    result = self.file()
                    self.assertEqual((result.returncode, result.stdout), (1, ""), result.stderr)
                    self.assertIn("broken", result.stderr)
                    self.assertEqual(len(self.posts()), posts)

    def test_missing_forge_command_exits_1(self):
        result = self.run_command("--input-json", "-", stdin=json.dumps(GRIPE), FILE_GRIPE_TEA=str(self.tmp / "gone"))
        self.assertEqual(result.returncode, 1)
        self.assertIn("cannot run tea", result.stderr)

    def test_a_repository_moved_to_another_owner_is_refused(self):
        for origin in (GITHUB.format("kit"), FORGEJO.format("nix-configs")):
            with self.subTest(origin=origin):
                self.state |= {"origin": origin, "full_name": "HHS/kit"}
                self.assert_refused(self.file(), "another name")

    # --- Public repositories ----------------------------------------------

    # Split so gitleaks and this repository's own scans don't see a credential.
    LEAKS = {
        "local home path": ("/Users/" + "someone/code/x", "see /home/" + "someone/x", "/var/home/" + "someone",
                            "file:///home/" + "someone"),
        "tailnet hostname": ("https://box.tail1234.ts" + ".net/x",),
        "private forge hostname": ("https://git.snowboardtechie.com/bryan/x",),
        "private key": ("-----BEGIN OPENSSH " + "PRIVATE KEY-----", "-----BEGIN " + "PRIVATE KEY-----"),
        "API token": tuple(prefix + "abc123" for prefix in (
            "gh" + "p_", "gh" + "o_", "gh" + "s_", "github" + "_pat_", "s" + "k-", "AI" + "za", "xox" + "b-", "xox" + "p-",
            "glp" + "at-", "xa" + "pp-")) + ("AK" + "IA" + "ABCD1234" * 2, "AS" + "IA" + "ABCD1234" * 2,
                                         "np" + "m_" + "aB3d" * 9),
    }

    def test_public_github_leaks_are_refused_before_any_write(self):
        self.state |= {"origin": GITHUB.format("kit"), "private": False, "labels": []}
        for category, leaks in self.LEAKS.items():
            for number, leak in enumerate(leaks):
                field = ("title", "happened", "repro", "cost")[number % 4]
                with self.subTest(category=category, leak=leak, field=field):
                    result = self.file(**{field: f"Broken: {leak}"})
                    self.assert_refused(result, category)
                    self.assertNotIn(leak, result.stderr)

    def test_every_category_found_is_named(self):
        self.state |= {"origin": GITHUB.format("kit"), "private": False}
        self.assert_refused(self.file(happened=" ".join(leaks[0] for leaks in self.LEAKS.values())), *self.LEAKS)

    def test_ordinary_text_passes_the_public_scrub(self):
        self.state |= {"origin": GITHUB.format("kit"), "private": False}
        result = self.file(repro="Open src/home/index.ts and https://example.com/home/page, "
                                 "run the task-runner with ~/x, /Users/<name>/ and docs.tsx, "
                                 "npm_config_registry, npm_lifecycle_event, npm_package_json, AKIA and "
                                 "ASIAPACIFICREGIONALOFFICES")
        self.assertEqual(result.returncode, 0, result.stderr)

    def test_a_public_forgejo_repository_is_scrubbed_too(self):
        self.state["private"] = False
        self.assert_refused(self.file(cost=self.LEAKS["local home path"][0]), "local home path")

    def test_a_private_repository_is_not_scrubbed(self):
        for origin in (GITHUB.format("playground"), FORGEJO.format("nix-configs")):
            with self.subTest(origin=origin):
                self.state["origin"] = origin
                self.assertEqual(self.file(cost=self.LEAKS["local home path"][0]).returncode, 0)

    def test_unknown_visibility_files_nothing(self):
        for private in (None, "true"):
            with self.subTest(private=private):
                self.state |= {"origin": GITHUB.format("kit"), "private": private}
                result = self.file()
                self.assertEqual(result.returncode, 1)
                self.assertEqual(self.posts(), [])

    # --- Dry run ------------------------------------------------------------

    def test_dry_run_calls_no_forge(self):
        self.state["origin"] = FORGEJO.format("dotfiles")
        result = self.file("--dry-run")
        self.assertEqual(result.returncode, 0, result.stderr)
        for text in ("bryan/dotfiles-workspace", "Implementation repository: bryan/dotfiles", GRIPE["title"], "## Cost"):
            self.assertIn(text, result.stdout)
        self.assertEqual(self.calls(), [])

    def test_dry_run_scrubs_github_unless_private(self):
        leak = self.LEAKS["local home path"][0]
        self.state["origin"] = GITHUB.format("kit")
        self.assert_refused(self.file("--dry-run", cost=leak), "local home path")
        self.assertEqual(self.file("--dry-run", "--private", cost=leak).returncode, 0)
        self.state["origin"] = FORGEJO.format("nix-configs")
        self.assertEqual(self.file("--dry-run", cost=leak).returncode, 0)
        self.assert_refused(self.file("--dry-run", "--public", cost=leak), "local home path")

    def test_private_cannot_skip_the_real_visibility_check(self):
        self.state |= {"origin": GITHUB.format("kit"), "private": False}
        self.assertEqual(self.file("--private").returncode, 2)
        self.assertEqual(self.calls(), [])

    # --- Input --------------------------------------------------------------

    def body(self, result):
        self.assertEqual(result.returncode, 0, result.stderr)
        return json.loads(result.stdout)["body"]

    def test_parts_from_files_and_stdin(self):
        text = "line one\n\n```sh\necho \"$HOME\" 'x' `date`\n```"
        (self.tmp / "happened.md").write_text(text + "\n")
        body = self.body(self.run_command(
            "--dry-run", "--json", "--title", "t", "--happened-file", str(self.tmp / "happened.md"),
            "--repro-file", "-", "--cost", "c", stdin="from\nstdin\n"))
        self.assertIn(f"## What happened\n\n{text}\n\n## How to reproduce\n\nfrom\nstdin\n\n## Cost\n\nc\n", body)

    def test_json_input(self):
        body = self.body(self.run_command("--dry-run", "--json", "--input-json", "-", stdin=json.dumps(GRIPE)))
        self.assertIn("It failed twice.", body)
        partial = {k: v for k, v in GRIPE.items() if k != "cost"}
        path = self.tmp / "gripe.json"
        path.write_text(json.dumps(partial))
        self.assertIn("An hour.", self.body(self.run_command(
            "--dry-run", "--json", "--input-json", str(path), "--cost", "An hour.")))

    def test_empty_json_path_is_refused_even_with_every_part_given(self):
        self.assert_refused(self.file("--input-json", ""), "cannot read")
        self.assertEqual(self.calls(), [])

    def test_bad_input_is_refused(self):
        for args, stdin in (
            (["--input-json", "-"], "not json"),
            (["--input-json", "-"], "[]"),
            (["--input-json", "-"], json.dumps({**GRIPE, "repo": "x"})),
            (["--input-json", "-"], json.dumps({**GRIPE, "cost": "  "})),
            (["--input-json", "-"], json.dumps({**GRIPE, "cost": 5})),
            (["--input-json", "-"], json.dumps({**GRIPE, "title": "two\nlines"})),
            (["--input-json", "-"], json.dumps({**GRIPE, "title": "x" * 256})),
            (["--input-json", "-", "--cost", "again"], json.dumps(GRIPE)),
            (["--input-json", "-", "--cost-file", "-"], json.dumps(GRIPE)),
            (["--input-json", "/nonexistent.json"], ""),
            (["--title", "t", "--happened", "h", "--repro", "r"], ""),
            (["--cost", "c", "--cost-file", "-"], ""),
        ):
            with self.subTest(args=args, stdin=stdin[:40]):
                self.assertEqual(self.run_command(*args, stdin=stdin).returncode, 2)
                self.assertEqual(self.calls(), [])


if __name__ == "__main__":
    unittest.main()
