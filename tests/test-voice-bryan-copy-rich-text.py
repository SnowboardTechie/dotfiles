"""Tests for dot-agents/skills/voice-bryan/scripts/copy_rich_text.py. Never touches the real clipboard."""
import contextlib
import importlib.util
import io
import json
import pathlib
import subprocess
import sys
import unittest
from unittest import mock

SKILL = pathlib.Path(__file__).resolve().parent.parent / "dot-agents/skills/voice-bryan"
SCRIPT = SKILL / "scripts/copy_rich_text.py"
spec = importlib.util.spec_from_file_location("copy_rich_text", SCRIPT)
crt = importlib.util.module_from_spec(spec)
spec.loader.exec_module(crt)

URL = "https://example.test/org/repo/pull/1569"
REVIEW = f"[PR #1569]({URL}) switching the Python SDK's schemas is ready for review, @Reviewer Name"


class Render(unittest.TestCase):
    def check(self, text, html, plain):
        self.assertEqual(crt.render_html(text), html)
        self.assertEqual(crt.render_plain(text), plain)

    def test_single_review_request_keeps_apostrophe_literal(self):
        rest = " switching the Python SDK's schemas is ready for review, @Reviewer Name"
        self.check(REVIEW, f'<a href="{URL}">PR #1569</a>{rest}', f"PR #1569 ({URL}){rest}")

    def test_multiple_links(self):
        self.check(
            "[#1](https://a.test/1) and [#2](http://a.test/2)",
            '<a href="https://a.test/1">#1</a> and <a href="http://a.test/2">#2</a>',
            "#1 (https://a.test/1) and #2 (http://a.test/2)",
        )

    def test_consolidated_queue(self):
        self.check(
            "Sharing these in priority order:\n\n[#1](https://a.test/1) one\r\n\r\n[#2](https://a.test/2) two\rend\n",
            'Sharing these in priority order:<br><br><a href="https://a.test/1">#1</a> one'
            '<br><br><a href="https://a.test/2">#2</a> two<br>end',
            "Sharing these in priority order:\n\n#1 (https://a.test/1) one\n\n#2 (https://a.test/2) two\nend",
        )

    def test_escaping(self):
        self.check(
            '[a & <b>](https://a.test/?x=1&y="2") < > & "q" it\'s',
            '<a href="https://a.test/?x=1&amp;y=&quot;2&quot;">a &amp; &lt;b&gt;</a> &lt; &gt; &amp; "q" it\'s',
            'a & <b> (https://a.test/?x=1&y="2") < > & "q" it\'s',
        )

    def test_inline_code(self):
        self.check("run `foo <x>` now", "run <code>foo &lt;x&gt;</code> now", "run `foo <x>` now")

    def test_link_inside_code_stays_literal(self):
        text = "`[a](https://a.test)`"
        self.check(text, "<code>[a](https://a.test)</code>", text)

    def test_code_and_brackets_inside_label(self):
        self.check(
            "[[SGG] fix `x`](https://a.test)",
            '<a href="https://a.test">[SGG] fix <code>x</code></a>',
            "[SGG] fix `x` (https://a.test)",
        )

    def test_parentheses_in_url(self):
        self.check(
            "([wiki](https://a.test/x_(y)))",
            '(<a href="https://a.test/x_(y)">wiki</a>)',
            "(wiki (https://a.test/x_(y)))",
        )

    def test_other_schemes_stay_literal(self):
        for url in ("javascript:alert`1`", "javascript:https://a.test", "data:text/html,hi", "ftp://a.test", "/x"):
            text = f"[a]({url})"
            with self.subTest(url):
                self.assertNotIn("<a", crt.render_html(text))
                self.assertEqual(crt.render_plain(text), text)

    def test_surrounding_blank_lines_go(self):
        self.check("\n  \n\nhi\n\n", "hi", "hi")

    def test_empty_refused(self):
        for text in ("", " \n\t\r\n"):
            for render in (crt.render_html, crt.render_plain):
                with self.subTest(text=text, render=render.__name__), self.assertRaises(ValueError):
                    render(text)


class CommandLine(unittest.TestCase):
    def run_script(self, *args, stdin=""):
        return subprocess.run([sys.executable, str(SCRIPT), *args], input=stdin.encode(), capture_output=True)

    def test_dry_run_sources_agree(self):
        text = REVIEW + " 🚀"
        expected = {"html": crt.render_html(text), "plain": crt.render_plain(text)}
        for args, stdin in ((("--text", text), ""), ((), text + "\n"), (("-",), text)):
            with self.subTest(args):
                done = self.run_script("--dry-run", *args, stdin=stdin)
                self.assertEqual(done.returncode, 0, done.stderr)
                self.assertEqual(json.loads(done.stdout), expected)

    def test_file_argument(self):
        done = self.run_script("--dry-run", str(SCRIPT))
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertIn("#!/usr/bin/env python3", json.loads(done.stdout)["plain"])

    def test_failures_exit_nonzero_and_say_why(self):
        for args, reason in ((("--text", " "), b"empty"), ((), b"empty"), (("/nonexistent/draft",), b"No such file")):
            with self.subTest(args):
                done = self.run_script("--dry-run", *args)
                self.assertNotEqual(done.returncode, 0)
                self.assertEqual(done.stdout, b"")
                self.assertIn(reason, done.stderr)


@unittest.skipUnless(sys.platform == "darwin", "needs AppKit")
class MacPasteboard(unittest.TestCase):
    def test_round_trip_on_a_throwaway_pasteboard(self):
        text = REVIEW + "\n\ncafé 🚀"
        html, plain = crt.render_html(text), crt.render_plain(text)
        self.assertEqual(crt.copy_macos(html, plain, unique_pasteboard=True), (html, plain))

    def test_content_the_pasteboard_would_truncate_raises(self):
        with self.assertRaises(RuntimeError):
            crt.copy_macos("a", "a\0b", unique_pasteboard=True)


class Dispatch(unittest.TestCase):
    def copy(self, platform, env=None, wl_copy=None, exit_code=0):
        """Run main() on a pretend machine; returns (exit code, stdout, stderr, subprocess.run mock)."""
        out, err = io.StringIO(), io.StringIO()
        with mock.patch.object(crt.sys, "platform", platform), \
                mock.patch.dict(crt.os.environ, env or {}, clear=True), \
                mock.patch.object(crt.shutil, "which", return_value=wl_copy), \
                mock.patch.object(crt.subprocess, "run", return_value=mock.Mock(returncode=exit_code)) as run, \
                mock.patch.object(crt, "copy_macos") as self.mac, \
                contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = crt.main(["--text", REVIEW])
        return code, out.getvalue(), err.getvalue(), run

    def test_macos(self):
        code, out, _, run = self.copy("darwin")
        self.assertEqual((code, json.loads(out)), (0, {"copied": True, "backend": "macos"}))
        self.mac.assert_called_once_with(crt.render_html(REVIEW), crt.render_plain(REVIEW))
        run.assert_not_called()

    def test_macos_over_ssh_fails_closed(self):
        for env in ({"SSH_CONNECTION": "192.0.2.1 50000 192.0.2.2 22"}, {"SSH_TTY": "/dev/ttys001"}):
            with self.subTest(env):
                code, out, err, run = self.copy("darwin", env)
                self.assertEqual((code, out), (1, ""))
                self.assertIn("SSH session", err)
                self.mac.assert_not_called()
                run.assert_not_called()

    def test_wayland(self):
        code, out, _, run = self.copy("linux", {"WAYLAND_DISPLAY": "wayland-1"}, "/usr/bin/wl-copy")
        self.assertEqual((code, json.loads(out)), (0, {"copied": True, "backend": "wayland"}))
        self.assertEqual(run.call_args.args[0], ["wl-copy", "--type", "text/html"])
        self.assertEqual(run.call_args.kwargs["input"], crt.render_html(REVIEW).encode())
        self.mac.assert_not_called()

    def test_wayland_failure(self):
        code, out, err, _ = self.copy("linux", {"WAYLAND_DISPLAY": "wayland-1"}, "/usr/bin/wl-copy", exit_code=3)
        self.assertEqual((code, out), (1, ""))
        self.assertIn("wl-copy exited 3", err)

    def test_no_clipboard(self):
        for env, wl_copy in (({}, "/usr/bin/wl-copy"), ({"WAYLAND_DISPLAY": "wayland-1"}, None)):
            with self.subTest(env):
                code, out, err, run = self.copy("linux", env, wl_copy)
                self.assertEqual((code, out), (1, ""))
                self.assertIn("no rich-text clipboard", err)
                run.assert_not_called()


class Contract(unittest.TestCase):
    def test_script_avoids_the_denied_command(self):
        self.assertNotIn("osascript", SCRIPT.read_text(encoding="utf-8"))

    def test_skill_points_at_the_script(self):
        for doc in ("SKILL.md", "references/core-traits.md"):
            with self.subTest(doc):
                self.assertIn("scripts/copy_rich_text.py", (SKILL / doc).read_text(encoding="utf-8"))


if __name__ == "__main__":
    unittest.main()
