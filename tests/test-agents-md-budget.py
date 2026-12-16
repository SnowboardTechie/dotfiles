#!/usr/bin/env python3
"""Keep AGENTS.md and GLOBAL-CORE.md inside Antigravity's per-file cap.

Antigravity CLI silently truncates an AGENTS.md past 24,000 bytes, so the
second half of an oversized file never reaches the model. Long notes belong in
dot-agents/docs/agent-tooling.md, linked from AGENTS.md; this test also keeps
those links from going stale.
"""

import re
import unittest
from pathlib import Path
from urllib.parse import unquote

ROOT = Path(__file__).resolve().parent.parent
AGENTS = ROOT / "AGENTS.md"
GLOBAL_CORE = ROOT / "dot-agents" / "GLOBAL-CORE.md"
CAP = 24_000

SECTIONS = (
    "## OVERVIEW",
    "## WHERE TO LOOK",
    "## DEPLOYMENT PROFILES",
    "## CONVENTIONS",
    "## ANTI-PATTERNS",
    "## STOW QUIRKS",
    "## GIT IDENTITY",
    "## REPOSITORY DELIVERY",
    "## COMMANDS",
    "## NOTES",
)

LINK = re.compile(r"(?<!!)\[[^\]]*\]\(([^)\s]+)\)")
FENCE = re.compile(r"^```.*?^```", re.S | re.M)
INLINE_CODE = re.compile(r"`[^`\n]*`")
HEADING = re.compile(r"^#{1,6}\s+(.+?)\s*#*\s*$", re.M)


def prose(text):
    return INLINE_CODE.sub("", FENCE.sub("", text))


def anchors(path):
    """GitHub-style heading anchors, with -1, -2 suffixes for repeats."""
    seen = {}
    result = set()
    for heading in HEADING.findall(FENCE.sub("", path.read_text(encoding="utf-8"))):
        heading = re.sub(r"\[([^\]]*)\]\([^)]*\)", r"\1", heading)
        slug = re.sub(r"[^\w\- ]", "", heading.strip().lower()).replace(" ", "-")
        count = seen.get(slug, 0)
        seen[slug] = count + 1
        result.add(slug if count == 0 else f"{slug}-{count}")
    return result


class AgentsMdBudget(unittest.TestCase):
    def assert_under_cap(self, path):
        self.assertTrue(path.is_file(), f"{path} is missing")
        size = len(path.read_text(encoding="utf-8").encode("utf-8"))
        self.assertLessEqual(size, CAP, f"{path.relative_to(ROOT)} is {size} bytes; Antigravity truncates past {CAP}")

    def test_agents_md_fits_antigravity_cap(self):
        self.assert_under_cap(AGENTS)

    def test_global_core_fits_antigravity_cap(self):
        self.assert_under_cap(GLOBAL_CORE)

    def test_key_sections_present(self):
        lines = set(AGENTS.read_text(encoding="utf-8").splitlines())
        missing = [section for section in SECTIONS if section not in lines]
        self.assertEqual(missing, [], "AGENTS.md lost these sections")

    def test_relative_links_resolve(self):
        text = prose(AGENTS.read_text(encoding="utf-8"))
        targets = LINK.findall(text)
        self.assertTrue(
            any("dot-agents/docs/agent-tooling.md" in t for t in targets),
            "AGENTS.md no longer points at dot-agents/docs/agent-tooling.md",
        )
        for target in targets:
            if re.match(r"^[a-z][a-z0-9+.-]*:", target):
                continue  # http:, https:, mailto:
            file_part, _, anchor = target.partition("#")
            path = (AGENTS.parent / unquote(file_part)).resolve() if file_part else AGENTS
            with self.subTest(link=target):
                self.assertTrue(path.is_file(), f"AGENTS.md links to missing {file_part}")
                if anchor and path.suffix == ".md":
                    self.assertIn(anchor, anchors(path), f"{file_part} has no heading for #{anchor}")

    def test_agent_tooling_links_resolve(self):
        doc = ROOT / "dot-agents" / "docs" / "agent-tooling.md"
        for target in LINK.findall(prose(doc.read_text(encoding="utf-8"))):
            if re.match(r"^[a-z][a-z0-9+.-]*:", target):
                continue
            file_part, _, anchor = target.partition("#")
            path = (doc.parent / unquote(file_part)).resolve() if file_part else doc
            with self.subTest(link=target):
                self.assertTrue(path.is_file(), f"agent-tooling.md links to missing {file_part}")
                if anchor and path.suffix == ".md":
                    self.assertIn(anchor, anchors(path), f"{file_part} has no heading for #{anchor}")


if __name__ == "__main__":
    unittest.main()
