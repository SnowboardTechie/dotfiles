// Tests for dot-pi/agent/extensions/pi-split.ts (the /split and /split-fork commands).
// The Rex side is the next-session launcher, tested in tests/test-next-session-launch.py.
// Run: node --test tests/test-pi-split.ts
import { test } from "node:test";
import assert from "node:assert/strict";
import { existsSync, mkdtempSync, mkdirSync, symlinkSync } from "node:fs";
import { tmpdir } from "node:os";
import { dirname, join, resolve } from "node:path";
import { fileURLToPath } from "node:url";
import { launchArgs, launcherPath, paneName } from "../dot-pi/agent/extensions/pi-split.ts";

const repo = resolve(dirname(fileURLToPath(import.meta.url)), "..");
const extension = join(repo, "dot-pi", "agent", "extensions", "pi-split.ts");

test("the launcher is found through the ~/.pi symlink", () => {
	const home = mkdtempSync(join(tmpdir(), "pi-split-test-"));
	mkdirSync(join(home, "extensions"));
	const link = join(home, "extensions", "pi-split.ts");
	symlinkSync(extension, link);
	const found = launcherPath(link);
	assert.equal(found, join(repo, "dot-agents", "skills", "next-session", "scripts", "launch_next_session.py"));
	assert.ok(existsSync(found));
});

test("a split carries the model, thinking level and prompt, and no subscription", () => {
	const args = launchArgs({
		launcher: "/r/launch.py", name: "split-ab12", cwd: "/w",
		model: { provider: "claude-code", id: "claude-opus-5-5" }, thinking: "medium",
		promptFile: "/t/prompt.md",
	});
	assert.deepEqual(args, ["/r/launch.py", "launch", "--agent", "pi", "--name", "split-ab12", "--cwd", "/w",
		"--prompt-file", "/t/prompt.md", "--model", "claude-code/claude-opus-5-5", "--thinking", "medium"]);
});

test("a fork without a prompt passes the session file and no prompt", () => {
	const args = launchArgs({ launcher: "/r/l.py", name: "fork-0001", cwd: "/w", forkFile: "/s/a.jsonl" });
	assert.deepEqual(args, ["/r/l.py", "launch", "--agent", "pi", "--name", "fork-0001", "--cwd", "/w",
		"--fork", "/s/a.jsonl"]);
});

test("pane names satisfy the launcher's name rule", () => {
	for (const fork of [true, false]) assert.match(paneName(fork), /^[a-z][a-z0-9_-]{0,31}$/);
});

test("a Pi with REX_BLOCK but no REX_SESSION (Rex 1.0 panes) is not refused as outside Rex", async () => {
	const { default: init } = await import("../dot-pi/agent/extensions/pi-split.ts");
	const handlers = new Map<string, Function>();
	init({ registerCommand: (name: string, c: any) => handlers.set(name, c.handler), getThinkingLevel: () => "medium" } as never);
	const saved = { block: process.env.REX_BLOCK, session: process.env.REX_SESSION };
	const said: string[] = [];
	const ctx = { hasUI: true, ui: { notify: (m: string) => said.push(m) }, sessionManager: { getSessionFile: () => undefined } };
	try {
		process.env.REX_BLOCK = "block:me";
		delete process.env.REX_SESSION;
		// /split-fork with nothing saved stops at the fork check, after the Rex check, without launching.
		await handlers.get("split-fork")!("", ctx);
		assert.deepEqual(said, ["/split-fork: this session has nothing saved to fork yet."]);
		said.length = 0;
		delete process.env.REX_BLOCK;
		await handlers.get("split-fork")!("", ctx);
		assert.deepEqual(said, ["/split-fork needs a Pi running in a Rex pane."]);
	} finally {
		if (saved.block === undefined) delete process.env.REX_BLOCK; else process.env.REX_BLOCK = saved.block;
		if (saved.session === undefined) delete process.env.REX_SESSION; else process.env.REX_SESSION = saved.session;
	}
});

test("the extension registers /split and /split-fork", async () => {
	const { default: init } = await import("../dot-pi/agent/extensions/pi-split.ts");
	const names: string[] = [];
	init({ registerCommand: (name: string) => names.push(name) } as never);
	assert.deepEqual(names, ["split", "split-fork"]);
});
