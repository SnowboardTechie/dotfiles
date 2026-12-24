#!/usr/bin/env python3
"""File a gripe: an issue labelled `agent-gripe` recording friction met during a task.

Runs as the `file-gripe` command. Gripes go only to Bryan's personal
repositories: `bryan/*` on git.snowboardtechie.com (Forgejo) and
`SnowboardTechie/*` on GitHub. Any other origin is refused before anything is
sent. Gripes about `bryan/dotfiles` and `bryan/pi-bots` go to the private
`bryan/dotfiles-workspace`, naming the implementation repository.

A gripe bound for a public repository is refused when it holds a local home
path, a private hostname or anything shaped like a credential. The refusal
names the categories found, never the text.

Give each part as an option, from a file (`-` is standard input), or all of
them as one JSON object with the keys title, happened, repro and cost.

Exit codes: 0 filed (or previewed), 1 a forge call failed, 2 refused or bad
input. Nothing is ever filed on exit 2.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

FORGEJO_HOST = "git.snowboardtechie.com"
GITHUB_HOST = "github.com"
# host -> (forge, owner as the forge spells it, SSH/HTTPS ports a remote may name)
ALLOWED = {
    FORGEJO_HOST: ("forgejo", "bryan", (None, 5518)),
    GITHUB_HOST: ("github", "SnowboardTechie", (None,)),
}
ROUTED = {"dotfiles", "pi-bots"}
ROUTED_TRACKER = "dotfiles-workspace"

LABEL = "agent-gripe"
LABEL_COLOR = "d97706"
LABEL_DESCRIPTION = "Agent-filed friction encountered during a task"
MARKER = "<!-- agent-gripe: v1 -->"
FIELDS = ("title", "happened", "repro", "cost")
TITLE_LIMIT = 255  # Forgejo's; GitHub allows 256

REPO_NAME = re.compile(r"[A-Za-z0-9._-]+")
SCP_REMOTE = re.compile(r"(?:[A-Za-z0-9._-]+@)?([A-Za-z0-9.-]+):([^/:\s][^:\s]*)")

SCRUB = (
    # /Users is matched anywhere. /home only at the start of a path, so
    # src/home/index.ts passes.
    ("local home path", re.compile(r"/Users/[A-Za-z0-9._-]+|(?<![A-Za-z0-9_.-])(?:/var|/usr)?/home/[A-Za-z0-9._-]+")),
    ("tailnet hostname", re.compile(r"\.ts\.net\b", re.I)),
    ("private forge hostname", re.compile(re.escape(FORGEJO_HOST), re.I)),
    ("private key", re.compile(r"-----BEGIN [A-Z0-9 ]*PRIVATE KEY")),
    (
        "API token",
        re.compile(
            r"gh[opsur]_[A-Za-z0-9]|github_pat_|glpat-|(?<![A-Za-z0-9])sk-[A-Za-z0-9]|AIza[A-Za-z0-9_-]"
            r"|xox[baprs]-|xapp-|(?<![A-Za-z0-9])(?:AKIA|ASIA)[A-Z0-9]{16}(?![A-Za-z0-9])"
            # 20 unbroken characters, so npm_config_registry passes.
            r"|(?<![A-Za-z0-9_])npm_[A-Za-z0-9]{20}"
        ),
    ),
)


class Refused(Exception):
    """The gripe may not be filed as given. Exit 2."""


class ForgeError(Exception):
    """A forge call failed or answered unexpectedly. Exit 1."""


@dataclass(frozen=True)
class Repository:
    forge: str
    owner: str
    name: str

    @property
    def slug(self) -> str:
        return f"{self.owner}/{self.name}"


def parse_origin(origin: str) -> Repository:
    """The allowed repository `origin` names. Never echoes a URL, which may hold a credential."""
    refusal = Refused(
        "this origin is not a personal repository. Gripes go only to bryan/* on "
        f"{FORGEJO_HOST} and SnowboardTechie/* on {GITHUB_HOST}, over SSH or HTTPS"
    )
    origin = origin.strip()
    port = None
    if "://" in origin:
        try:
            url = urlsplit(origin)
            host, port = url.hostname or "", url.port
        except ValueError:
            raise refusal from None
        if url.scheme not in ("ssh", "https") or url.query or url.fragment:
            raise refusal
        path = url.path.removeprefix("/")
    else:
        match = SCP_REMOTE.fullmatch(origin)
        if not match:
            raise refusal
        host, path = match.groups()

    allowed = ALLOWED.get(host.lower())
    if not allowed:
        raise refusal
    forge, allowed_owner, ports = allowed
    owner, _, name = path.removesuffix("/").partition("/")
    name = name.removesuffix(".git")
    if port not in ports or owner.lower() != allowed_owner.lower():
        raise refusal
    if not REPO_NAME.fullmatch(name) or name in (".", ".."):
        raise refusal
    return Repository(forge, allowed_owner, name)


def origin_of(directory: str) -> str:
    git = os.environ.get("FILE_GRIPE_GIT") or "git"
    try:
        result = subprocess.run(
            [git, "-C", directory, "remote", "get-url", "origin"],
            capture_output=True, text=True, check=False,
        )
    except OSError as exc:
        raise Refused(f"cannot run git: {exc.strerror}") from None
    if result.returncode != 0 or not result.stdout.strip():
        raise Refused(
            f"{directory} is not inside a Git repository with an 'origin' remote. "
            "Pass --repo <path> or --origin <git remote URL>"
        )
    return result.stdout.strip()


def route(source: Repository) -> tuple[Repository, str | None]:
    """The repository whose tracker takes the gripe, and the implementation repository if it differs."""
    if source.forge == "forgejo" and source.name.lower() in ROUTED:
        return Repository("forgejo", source.owner, ROUTED_TRACKER), f"{source.owner}/{source.name.lower()}"
    return source, None


def scrub(text: str) -> list[str]:
    return [category for category, pattern in SCRUB if pattern.search(text)]


def build_body(gripe: dict[str, str], implementation: str | None) -> str:
    parts = [MARKER]
    if implementation:
        parts[0] += f"\nImplementation repository: {implementation}"
    parts += [
        f"## What happened\n\n{gripe['happened']}",
        f"## How to reproduce\n\n{gripe['repro']}",
        f"## Cost\n\n{gripe['cost']}",
    ]
    return "\n\n".join(parts) + "\n"


class Tracker:
    """The few API calls a gripe needs, on one repository, through `tea` or `gh`."""

    def __init__(self, repo: Repository) -> None:
        self.repo = repo

    def request(self, path: str, payload: dict[str, Any] | None = None) -> Any:
        method = "GET" if payload is None else "POST"
        endpoint = f"repos/{self.repo.slug}{path}"
        if self.repo.forge == "forgejo":
            tool = "tea"
            command = [os.environ.get("FILE_GRIPE_TEA") or "tea", "api", "--login", FORGEJO_HOST, "--method", method]
            if payload is not None:
                command += ["--data", "@-"]
            command.append(f"/{endpoint}")
        else:
            tool = "gh"
            command = [os.environ.get("FILE_GRIPE_GH") or "gh", "api", "--hostname", GITHUB_HOST, "--method", method]
            if payload is not None:
                command += ["--input", "-"]
            command.append(endpoint)
        what = f"{tool} api {method} {endpoint}"
        try:
            result = subprocess.run(
                command, input=json.dumps(payload) if payload is not None else "",
                capture_output=True, text=True, check=False,
            )
        except OSError as exc:
            raise ForgeError(f"{what}: cannot run {tool}: {exc.strerror}") from None
        if result.returncode != 0:
            raise ForgeError(f"{what} failed: {result.stderr.strip()[:500]}")
        try:
            return json.loads(result.stdout)
        except json.JSONDecodeError:
            raise ForgeError(f"{what} did not answer with JSON") from None

    def is_public(self) -> bool:
        """Whether the repository is public. Raises unless the forge says so for this very repository."""
        info = self.request("")
        # tea exits 0 on an HTTP error, and gh follows a moved repository to its new owner.
        if not isinstance(info, dict) or not isinstance(info.get("private"), bool):
            raise ForgeError(f"cannot read whether {self.repo.slug} is public{error_message(info)}")
        if str(info.get("full_name", "")).lower() != self.repo.slug.lower():
            raise Refused(f"{self.repo.slug} now lives under another name; update the origin remote")
        return not info["private"]

    def ensure_label(self) -> Any:
        """The `agent-gripe` label as an issue names it (Forgejo: id, GitHub: name), created only if missing."""
        size = "limit=50" if self.repo.forge == "forgejo" else "per_page=100"
        page = 1
        label = None
        while label is None:
            labels = self.request(f"/labels?{size}&page={page}")
            if not isinstance(labels, list):
                raise ForgeError(f"cannot list the labels of {self.repo.slug}{error_message(labels)}")
            if not labels:
                break
            # GitHub label names ignore case; Forgejo's don't.
            label = next(
                (item for item in labels
                 if item["name"] == LABEL or (self.repo.forge == "github" and item["name"].lower() == LABEL)),
                None,
            )
            page += 1
        if label is None:
            color = f"#{LABEL_COLOR}" if self.repo.forge == "forgejo" else LABEL_COLOR
            label = self.request("/labels", {"name": LABEL, "color": color, "description": LABEL_DESCRIPTION})
            if not isinstance(label, dict) or label.get("name") != LABEL:
                raise ForgeError(f"cannot create the {LABEL} label on {self.repo.slug}{error_message(label)}")
        return label["id"] if self.repo.forge == "forgejo" else label["name"]

    def create_issue(self, title: str, body: str, label: Any) -> dict[str, Any]:
        issue = self.request("/issues", {"title": title, "body": body, "labels": [label]})
        if not isinstance(issue, dict) or not issue.get("html_url"):
            raise ForgeError(
                f"{self.repo.slug} did not confirm the issue{error_message(issue)} (look for it before filing again)"
            )
        return issue


def error_message(answer: Any) -> str:
    message = answer.get("message") if isinstance(answer, dict) else None
    return f": {message}" if message else ""


def read_input(source: str) -> str:
    try:
        return sys.stdin.read() if source == "-" else Path(source).read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError) as exc:
        raise Refused(f"cannot read {source}: {exc}") from None


def read_gripe(args: argparse.Namespace) -> dict[str, str]:
    sources = [args.input_json, *(getattr(args, f"{field}_file") for field in FIELDS[1:])]
    if sources.count("-") > 1:
        raise Refused("only one input can come from standard input")
    gripe: dict[str, Any] = {}
    if args.input_json is not None:
        try:
            gripe = json.loads(read_input(args.input_json))
        except json.JSONDecodeError as exc:
            raise Refused(f"--input-json is not valid JSON: {exc}") from None
        if not isinstance(gripe, dict) or set(gripe) - set(FIELDS):
            raise Refused(f"--input-json takes one object with the keys {', '.join(FIELDS)}")
    for field in FIELDS:
        value = getattr(args, field)
        path = getattr(args, f"{field}_file", None)
        if path is not None:
            value = read_input(path)
        if value is None:
            continue
        if field in gripe:
            raise Refused(f"{field} is given twice, as an option and in --input-json")
        gripe[field] = value
    for field in FIELDS:
        if not isinstance(gripe.get(field), str) or not gripe[field].strip():
            raise Refused(f"{field} is missing or empty")
        gripe[field] = gripe[field].strip()
    if len(gripe["title"].splitlines()) > 1 or len(gripe["title"]) > TITLE_LIMIT:
        raise Refused(f"title must be one line of at most {TITLE_LIMIT} characters")
    return gripe


def parse_args(argv: list[str] | None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        prog="file-gripe", description=__doc__, allow_abbrev=False,
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    parser.add_argument("--title", help="one line naming the friction")
    for field, what in (
        ("happened", "what happened"),
        ("repro", "how to reproduce it"),
        ("cost", "what it cost (time, retries, a workaround)"),
    ):
        group = parser.add_mutually_exclusive_group()
        group.add_argument(f"--{field}", metavar="TEXT", help=what)
        group.add_argument(f"--{field}-file", metavar="PATH", help=f"{what}, read from a file")
    parser.add_argument("--input-json", metavar="PATH", help="read the parts from a JSON object")
    where = parser.add_mutually_exclusive_group()
    where.add_argument("--repo", default=".", metavar="PATH", help="checkout the gripe is about (default: here)")
    where.add_argument("--origin", metavar="URL", help="its remote URL, instead of reading it from a checkout")
    parser.add_argument("--dry-run", action="store_true", help="print what would be filed; calls no forge")
    visibility = parser.add_mutually_exclusive_group()
    visibility.add_argument("--public", action="store_true", help="scrub as for a public repository, whatever it is")
    visibility.add_argument(
        "--private", action="store_true",
        help="with --dry-run: the GitHub repository is private, so skip the scrub",
    )
    parser.add_argument("--json", action="store_true", help="print the result as JSON")
    args = parser.parse_args(argv)
    if args.private and not args.dry_run:
        parser.error("--private needs --dry-run; otherwise the forge says whether the repository is private")
    return args


def run(args: argparse.Namespace) -> None:
    source = parse_origin(args.origin if args.origin is not None else origin_of(args.repo))
    repo, implementation = route(source)
    gripe = read_gripe(args)
    body = build_body(gripe, implementation)
    tracker = Tracker(repo)

    if args.dry_run:
        # No forge is asked, so a GitHub repository counts as public unless the caller says otherwise.
        must_scrub = args.public or (repo.forge == "github" and not args.private)
    else:
        must_scrub = tracker.is_public() or args.public
    if must_scrub:
        found = scrub(f"{gripe['title']}\n{body}")
        if found:
            raise Refused(
                f"{repo.slug} is or may be public and the gripe holds: {', '.join(found)}. "
                "Reword it with a reproduction local to the repository, then retry"
            )

    result = {
        "dry_run": args.dry_run,
        "forge": repo.forge,
        "repository": repo.slug,
        "implementation_repository": implementation,
        "label": LABEL,
        "title": gripe["title"],
    }
    if args.dry_run:
        result |= {"scrubbed": must_scrub, "body": body}
        text = (
            f"Would file on {repo.slug} ({repo.forge}), label {LABEL}, "
            f"public-repository scrub {'passed' if must_scrub else 'not run'}\n\n{gripe['title']}\n\n{body}"
        )
    else:
        issue = tracker.create_issue(gripe["title"], body, tracker.ensure_label())
        if LABEL not in [str(item.get("name", "")).lower() for item in issue.get("labels") or []]:
            print(f"file-gripe: warning: filed, but without the {LABEL} label; add it, don't file again", file=sys.stderr)
        result |= {"url": issue["html_url"], "number": issue.get("number")}
        text = issue["html_url"]
    print(json.dumps(result, indent=2) if args.json else text.rstrip("\n"))


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    try:
        run(args)
    except Refused as exc:
        print(f"file-gripe: refused: {exc}.", file=sys.stderr)
        return 2
    except ForgeError as exc:
        print(f"file-gripe: {exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
