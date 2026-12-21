// Tests for dot-agents/hooks/agy-rex-hook.ts (the Antigravity CLI's Rex briefing, naming and
// OSC 7577 Program Resume reporting) and the claim markers it shares with Pi through
// dot-agents/lib/rex-namer.ts.
// Run: node --test tests/test-agy-rex-hook.ts
import { test } from "node:test";
import assert from "node:assert/strict";
import { spawnSync } from "node:child_process";
import { chmodSync, existsSync, mkdirSync, mkdtempSync, readFileSync, statSync, symlinkSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { dirname, join, resolve } from "node:path";
import { fileURLToPath } from "node:url";
import { findAgyProcess, firedMarker, formatOsc7577, handle, ttyDevicePath, type Deps, type HookEvent } from "../dot-agents/hooks/agy-rex-hook.ts";
import { claimsDir, fileClaims, legacyClaimsDir, namerSettings, renameRule } from "../dot-agents/lib/rex-namer.ts";

const REPO = resolve(dirname(fileURLToPath(import.meta.url)), "..");
const HOOK = join(REPO, "dot-agents/hooks/agy-rex-hook.ts");
const CONV_1 = "11111111-1111-1111-1111-111111111111";
const CONV_2 = "22222222-2222-2222-2222-222222222222";
const TEST_TOKEN = "dummy-token-replace-me";
const FIXED_NOW_MS = 1795543200 * 1000;

function home() {
	const root = mkdtempSync(join(tmpdir(), "agy-rex-hook-"));
	return { root, env: { HOME: join(root, "home"), XDG_STATE_HOME: join(root, "state") } as NodeJS.ProcessEnv };
}

function deps(env: NodeJS.ProcessEnv, proc: { pid: number; tty?: string } | null = { pid: 4242, tty: "ttys009" }) {
	const rexCalls: string[][] = [];
	const launches: string[][] = [];
	const rexEnvs: NodeJS.ProcessEnv[] = [];
	const launchEnvs: NodeJS.ProcessEnv[] = [];
	const ttyWrites: { path: string; data: string }[] = [];
	const d: Deps = {
		env,
		agyProcess: () => proc ?? undefined,
		writeTty: (path, data) => void ttyWrites.push({ path, data }),
		now: () => FIXED_NOW_MS,
		rex: async (args, e) => (rexCalls.push(args), rexEnvs.push(e), "You're running in a Rex terminal.\n\nThe Rex setup for this agent is out of date. Run it.\n"),
		launch: (args, e) => void (launches.push(args), launchEnvs.push(e)),
		// No real process walk in unit tests.
		rexServer: () => undefined,
	};
	return { d, rexCalls, launches, rexEnvs, launchEnvs, ttyWrites };
}

const start = (extra: Partial<HookEvent> = {}): HookEvent => ({ hookEventName: "SessionStart", conversationId: CONV_1, cwd: "/work/dotfiles", ...extra });
const pre = (extra: Partial<HookEvent> = {}): HookEvent => ({ hookEventName: "PreInvocation", conversationId: CONV_1, cwd: "/work/dotfiles", invocationNum: 0, initialNumSteps: 1, lastUserInput: "fix the rex namer", ...extra });

test("formatOsc7577 matches the official OSC 7577 spec test vectors", () => {
	const nvim = formatOsc7577({
		pid: 74877,
		time: 1795543200,
		argv: ["nvim", "-S", "/home/user/.local/state/nvim/sessions/8f2c1d.vim"],
		token: TEST_TOKEN,
	});
	assert.equal(
		nvim,
		"\x1b]7577;pid=74877:time=1795543200:argv=bnZpbQ==,LVM=,L2hvbWUvdXNlci8ubG9jYWwvc3RhdGUvbnZpbS9zZXNzaW9ucy84ZjJjMWQudmlt:mac=9dbb99bfb856749a87563839d7ce9062818d78cf25909db93f309e0cd3b1909b\x1b\\",
	);

	const lazygit = formatOsc7577({
		pid: 74877,
		time: 1795543200,
		argv: ["lazygit"],
		cwd: "/home/user/src/project",
		token: TEST_TOKEN,
	});
	assert.equal(
		lazygit,
		"\x1b]7577;pid=74877:time=1795543200:argv=bGF6eWdpdA==:cwd=L2hvbWUvdXNlci9zcmMvcHJvamVjdA==:mac=35cb909805c380336efd3689a125acc774a9dec8422a1d21492ebec06ca758e1\x1b\\",
	);
});

test("formatOsc7577 validates inputs and enforces the 2048-byte limit", () => {
	assert.equal(formatOsc7577({ pid: 0, time: 1, argv: ["agy"], token: TEST_TOKEN }), undefined);
	assert.equal(formatOsc7577({ pid: 10, time: 0, argv: ["agy"], token: TEST_TOKEN }), undefined);
	assert.equal(formatOsc7577({ pid: 10, time: 1, argv: [], token: TEST_TOKEN }), undefined);
	assert.equal(formatOsc7577({ pid: 10, time: 1, argv: [""], token: TEST_TOKEN }), undefined);
	assert.equal(formatOsc7577({ pid: 10, time: 1, argv: ["agy"], token: "" }), undefined);
	assert.equal(formatOsc7577({ pid: 10, time: 1, argv: ["agy", "bad\narg"], token: TEST_TOKEN }), undefined);

	// Relative or control-character cwd is omitted rather than failing the report.
	const relCwd = formatOsc7577({ pid: 10, time: 1, argv: ["agy"], cwd: "relative/dir", token: TEST_TOKEN });
	assert.ok(relCwd && !relCwd.includes(":cwd="));

	// A huge cwd is dropped so the sequence stays within 2048 bytes.
	const droppedCwd = formatOsc7577({ pid: 10, time: 1, argv: ["agy"], cwd: "/" + "a".repeat(2000), token: TEST_TOKEN });
	assert.ok(droppedCwd && !droppedCwd.includes(":cwd=") && Buffer.byteLength(droppedCwd, "utf8") <= 2048);

	// Oversized argv cannot be truncated safely, so nothing is returned.
	assert.equal(formatOsc7577({ pid: 10, time: 1, argv: ["agy", "x".repeat(2000)], token: TEST_TOKEN }), undefined);
});

test("AGENT_HOOKS_DISABLE=1 is a no-op for every event", async () => {
	const { env } = home();
	const { d, rexCalls, launches, ttyWrites } = deps({ ...env, REX_BLOCK: "block:1", AGENT_HOOKS_DISABLE: "1", OSC7577_TOKEN: TEST_TOKEN });
	assert.deepEqual(await handle(start(), d), {});
	assert.deepEqual(await handle(pre({ artifactDirectoryPath: join(env.HOME!, "a") }), d), {});
	assert.deepEqual(rexCalls, []);
	assert.deepEqual(launches, []);
	assert.deepEqual(ttyWrites, []);
});

test("SessionStart in Rex injects Rex's briefing and the naming rule, and emits OSC 7577", async () => {
	const { env } = home();
	const { d, rexCalls, ttyWrites } = deps({ ...env, REX_BLOCK: "block:1", OSC7577_TOKEN: TEST_TOKEN });
	const out = await handle(start(), d);
	assert.deepEqual(Object.keys(out), ["injectSteps"]);
	const steps = out.injectSteps as any[];
	assert.equal(steps.length, 1);
	assert.deepEqual(Object.keys(steps[0]), ["systemMessage"]);
	assert.deepEqual(Object.keys(steps[0].systemMessage), ["systemMessage"]);
	assert.equal(steps[0].systemMessage.systemMessage, `You're running in a Rex terminal.\n\n${renameRule}`);
	assert.deepEqual(rexCalls, [["__internal", "session-start", "--agent", "agy", "--feature-session-naming=false"]]);
	assert.deepEqual(ttyWrites, [{
		path: "/dev/ttys009",
		data: formatOsc7577({ pid: 4242, time: 1795543200, argv: ["agy", "--conversation", CONV_1], cwd: "/work/dotfiles", token: TEST_TOKEN }),
	}]);
});

test("outside Rex, SessionStart injects nothing and without a token emits nothing", async () => {
	const { env } = home();
	const { d, rexCalls, ttyWrites } = deps(env);
	assert.deepEqual(await handle(start(), d), {});
	assert.deepEqual(rexCalls, []);
	assert.deepEqual(ttyWrites, []);
});

test("OSC 7577 fails open on missing agy process, non-UUID, ?? TTY, or throwing writeTty", async () => {
	const { env } = home();
	const baseEnv = { ...env, REX_BLOCK: "block:1", OSC7577_TOKEN: TEST_TOKEN };

	const noProc = deps(baseEnv, null);
	assert.ok((await handle(start(), noProc.d)).injectSteps);
	assert.deepEqual(noProc.ttyWrites, []);

	const badUuid = deps(baseEnv);
	await handle(start({ conversationId: "not-a-uuid" }), badUuid.d);
	assert.deepEqual(badUuid.ttyWrites, []);

	const noTty = deps(baseEnv, { pid: 4242, tty: "??" });
	await handle(start(), noTty.d);
	assert.deepEqual(noTty.ttyWrites, []);

	const failingWrite = deps(baseEnv);
	failingWrite.d.writeTty = () => {
		throw new Error("ENXIO");
	};
	assert.ok((await handle(start(), failingWrite.d)).injectSteps);
});

test("PI_REX_NO_RENAME=1 skips the briefing and the naming, but still emits OSC 7577", async () => {
	const { env } = home();
	const { d, rexCalls, launches, ttyWrites } = deps({ ...env, REX_BLOCK: "block:1", PI_REX_NO_RENAME: "1", OSC7577_TOKEN: TEST_TOKEN });
	assert.deepEqual(await handle(start(), d), {});
	assert.deepEqual(await handle(pre({ conversationId: CONV_2, artifactDirectoryPath: join(env.HOME!, "a") }), d), {});
	assert.deepEqual(rexCalls, []);
	assert.deepEqual(launches, []);
	assert.equal(ttyWrites.length, 2);
	assert.equal(ttyWrites[0].data, formatOsc7577({ pid: 4242, time: 1795543200, argv: ["agy", "--conversation", CONV_1], cwd: "/work/dotfiles", token: TEST_TOKEN }));
	assert.equal(ttyWrites[1].data, formatOsc7577({ pid: 4242, time: 1795543200, argv: ["agy", "--conversation", CONV_2], cwd: "/work/dotfiles", token: TEST_TOKEN }));
});

test("PreInvocation re-reports OSC 7577 only at invocationNum 0 (or omitted)", async () => {
	const { env } = home();
	const { d, ttyWrites } = deps({ ...env, REX_BLOCK: "block:1", OSC7577_TOKEN: TEST_TOKEN });
	assert.deepEqual(await handle(pre({ conversationId: CONV_2, invocationNum: 3 }), d), {});
	assert.equal(ttyWrites.length, 0);
	assert.deepEqual(await handle(pre({ conversationId: CONV_2, invocationNum: 0 }), d), {});
	assert.equal(ttyWrites.length, 1);
	assert.equal(ttyWrites[0].data, formatOsc7577({ pid: 4242, time: 1795543200, argv: ["agy", "--conversation", CONV_2], cwd: "/work/dotfiles", token: TEST_TOKEN }));
	assert.deepEqual(await handle(pre({ conversationId: CONV_2, invocationNum: undefined }), d), {});
	assert.equal(ttyWrites.length, 2);
});

test("PreInvocation starts the namer once, at the start of the first turn, and returns {}", async () => {
	const { env } = home();
	const artifacts = join(env.HOME!, "brain/conv-1");
	const { d, launches } = deps({ ...env, REX_BLOCK: "block:1" });
	assert.deepEqual(await handle(pre({ invocationNum: 1, artifactDirectoryPath: artifacts }), d), {});
	assert.deepEqual(launches, [], "not after a tool result");
	assert.deepEqual(await handle(pre({ artifactDirectoryPath: artifacts }), d), {});
	assert.deepEqual(launches, [["name", "--block", "block:1", "--session", "block:1", "--directory", "dotfiles", "--request", "fix the rex namer"]]);
	assert.ok(existsSync(join(artifacts, "scratch/.rex-namer-fired")));
	await handle(pre({ artifactDirectoryPath: artifacts, lastUserInput: "second turn" }), d);
	assert.equal(launches.length, 1, "a later turn doesn't name again");
});

test("without REX_SERVER, the enclosing Rex server is found and handed to rex and the namer", async () => {
	const { env } = home();
	const { d, rexEnvs, launchEnvs } = deps({ ...env, REX_BLOCK: "block:1" });
	let asked = 0;
	d.rexServer = () => (asked++, "unix:///tmp/custom-rex/server.sock");
	await handle(start(), d);
	await handle(pre({ artifactDirectoryPath: join(env.HOME!, "a") }), d);
	assert.equal(rexEnvs[0]?.REX_SERVER, "unix:///tmp/custom-rex/server.sock");
	assert.equal(launchEnvs[0]?.REX_SERVER, "unix:///tmp/custom-rex/server.sock");
	assert.equal(rexEnvs[0]?.REX_BLOCK, "block:1");
	assert.ok(asked >= 1);
});

test("a REX_SERVER Rex already set is kept, and no process walk happens", async () => {
	const { env } = home();
	const { d, rexEnvs, launchEnvs } = deps({ ...env, REX_BLOCK: "block:1", REX_SERVER: "unix:///given.sock" });
	d.rexServer = () => assert.fail("rexServer must not be called");
	await handle(start(), d);
	await handle(pre({ artifactDirectoryPath: join(env.HOME!, "a") }), d);
	assert.equal(rexEnvs[0]?.REX_SERVER, "unix:///given.sock");
	assert.equal(launchEnvs[0]?.REX_SERVER, "unix:///given.sock");
});

test("PreInvocation names nothing outside Rex, or for an empty request", async () => {
	const { env } = home();
	const outside = deps(env);
	await handle(pre({ artifactDirectoryPath: join(env.HOME!, "a") }), outside.d);
	assert.deepEqual(outside.launches, []);
	const inside = deps({ ...env, REX_BLOCK: "block:1" });
	await handle(pre({ artifactDirectoryPath: join(env.HOME!, "b"), lastUserInput: "  " }), inside.d);
	assert.deepEqual(inside.launches, []);
});

test("without an artifact directory, the marker is kept per conversation under the state directory", () => {
	const { env } = home();
	assert.equal(firedMarker({ conversationId: "c/1" }, env), join(env.XDG_STATE_HOME!, "rex-namer/agy-fired/c_1"));
});

test("findAgyProcess returns the nearest ancestor named agy or antigravity-cli with its TTY", () => {
	const tree: Record<number, { ppid: number; tty: string; comm: string }> = {
		900: { ppid: 800, tty: "ttys004", comm: "sh" },
		800: { ppid: 700, tty: "ttys004", comm: "/Applications/Antigravity.app/bin/agy" },
		700: { ppid: 1, tty: "ttys004", comm: "zsh" },
		600: { ppid: 500, tty: "ttys012", comm: "sh" },
		500: { ppid: 1, tty: "ttys012", comm: "antigravity-cli" },
		300: { ppid: 200, tty: "ttys001", comm: "sh" },
		200: { ppid: 1, tty: "ttys001", comm: "zsh" },
		// Cycle guard
		10: { ppid: 11, tty: "ttys002", comm: "sh" },
		11: { ppid: 10, tty: "ttys002", comm: "sh" },
	};
	const lookup = (pid: number) => tree[pid];
	assert.deepEqual(findAgyProcess(900, lookup, {}), { pid: 800, tty: "ttys004" });
	assert.deepEqual(findAgyProcess(600, lookup, {}), { pid: 500, tty: "ttys012" });
	assert.equal(findAgyProcess(300, lookup, {}), undefined);
	assert.equal(findAgyProcess(42, lookup, {}), undefined);
	assert.equal(findAgyProcess(10, lookup, {}), undefined);
	assert.deepEqual(findAgyProcess(900, lookup, { AGY_REX_HOOK_AGY_PID: "77", AGY_REX_HOOK_TTY: "/tmp/tty-out" }), { pid: 77, tty: "/tmp/tty-out" });
	assert.equal(findAgyProcess(900, lookup, { AGY_REX_HOOK_AGY_PID: "1" }), undefined);
});

test("ttyDevicePath normalizes ps TTY names and rejects unsafe values", () => {
	assert.equal(ttyDevicePath("ttys009"), "/dev/ttys009");
	assert.equal(ttyDevicePath("pts/3"), "/dev/pts/3");
	assert.equal(ttyDevicePath("/dev/ttys009"), "/dev/ttys009");
	assert.equal(ttyDevicePath("/tmp/fake-tty"), "/tmp/fake-tty");
	assert.equal(ttyDevicePath("??"), undefined);
	assert.equal(ttyDevicePath("?"), undefined);
	assert.equal(ttyDevicePath("-"), undefined);
	assert.equal(ttyDevicePath(""), undefined);
	assert.equal(ttyDevicePath("../etc/passwd"), undefined);
	assert.equal(ttyDevicePath("ttys009\n"), undefined);
});

test("claim markers are shared with Pi's legacy directory, both ways", () => {
	const { env } = home();
	const agy = fileClaims(undefined, undefined, env);
	assert.equal(claimsDir(env), join(env.XDG_STATE_HOME!, "rex-namer/sessions"));
	mkdirSync(legacyClaimsDir(env), { recursive: true });
	writeFileSync(join(legacyClaimsDir(env), "session_1.json"), "{}");
	assert.equal(agy.has("session:1"), true);
	assert.equal(agy.take("session:1", "Agy Name"), false);
	assert.equal(agy.take("session:2", "Agy Name"), true);
	assert.equal(existsSync(join(claimsDir(env), "session_2.json")), true);
	const pi = fileClaims(undefined, undefined, env);
	assert.equal(pi.has("session:2"), true);
	assert.equal(pi.take("session:2", "Pi Name"), false);
});

test("the namer's model and URL come from agent-config.json unless overridden", () => {
	const root = mkdtempSync(join(tmpdir(), "agy-rex-config-"));
	const config = JSON.parse(readFileSync(join(REPO, "dot-agents/agent-config.json"), "utf8"));
	config.roles.namer = { provider: "ollama", url: "http://cfg:1/", model: "cfg-model" };
	writeFileSync(join(root, "c.json"), JSON.stringify(config));
	assert.deepEqual(namerSettings({ AGENT_CONFIG_PATH: join(root, "c.json") }), { url: "http://cfg:1", model: "cfg-model" });
	assert.deepEqual(namerSettings({ AGENT_CONFIG_PATH: join(root, "c.json"), PI_REX_NAMER_MODEL: "m" }), { url: "http://cfg:1", model: "m" });
	assert.equal(namerSettings({ AGENT_CONFIG_PATH: join(root, "missing.json") }), undefined);
});

function fakeRexDir(root: string, server?: string) {
	const bin = join(root, "rexbin");
	mkdirSync(bin, { recursive: true });
	const log = join(root, "rex.log");
	const view = { session_id: "session:9", label: "dawn-canyon", windows: [{ window_id: "window:9", label: "Window 1bd453b0", layers: [{ blocks: [{ block_id: "block:9", label: "shell" }] }] }] };
	writeFileSync(join(bin, "rex"), `#!/bin/sh
printf '%s\\n' "$*" >> '${log}'
case "$*" in
  *"__internal session-start"*) printf "You're running in a Rex terminal.\\n" ;;
  *"session inspect"*)
    ${server ? `[ "$REX_SERVER" = '${server}' ] || { echo "no open block has ID" >&2; exit 1; }` : ":"}
    printf '%s' '${JSON.stringify(view)}' ;;
esac
`);
	chmodSync(join(bin, "rex"), 0o755);
	return { bin, log };
}

function runHook(path: string, event: HookEvent, env: Record<string, string>) {
	const base = { PATH: process.env.PATH ?? "", TMPDIR: process.env.TMPDIR ?? "/tmp", LANG: process.env.LANG ?? "en_US.UTF-8" };
	return spawnSync(process.execPath, [path], { input: JSON.stringify(event), env: { ...base, ...env }, encoding: "utf8", timeout: 20_000 });
}

test("run through a symlink, the hook prints protojson, writes OSC 7577 and names in the background", async () => {
	const root = mkdtempSync(join(tmpdir(), "agy-rex-e2e-"));
	const link = join(root, "hooks/agy-rex-hook.ts");
	mkdirSync(dirname(link), { recursive: true });
	symlinkSync(HOOK, link);
	const ttyFile = join(root, "fake-tty");
	writeFileSync(ttyFile, "");
	const { bin, log } = fakeRexDir(root);
	const env = {
		HOME: join(root, "home"),
		XDG_STATE_HOME: join(root, "state"),
		REX_BLOCK: "block:9",
		REX_BIN_DIR: bin,
		OSC7577_TOKEN: TEST_TOKEN,
		AGY_REX_HOOK_AGY_PID: "31337",
		AGY_REX_HOOK_TTY: ttyFile,
		PI_REX_NAMER_URL: "http://127.0.0.1:9",
	};

	const started = runHook(link, start({ cwd: "/work/dotfiles" }), env);
	assert.equal(started.status, 0, started.stderr);
	const out = JSON.parse(started.stdout);
	assert.equal(out.injectSteps[0].systemMessage.systemMessage, `You're running in a Rex terminal.\n\n${renameRule}`);
	const startSeq = readFileSync(ttyFile, "utf8");
	const startTime = Number(/;pid=31337:time=(\d+):/.exec(startSeq)?.[1]);
	assert.equal(startSeq, formatOsc7577({ pid: 31337, time: startTime, argv: ["agy", "--conversation", CONV_1], cwd: "/work/dotfiles", token: TEST_TOKEN }));

	writeFileSync(ttyFile, "");
	const t0 = Date.now();
	const invoked = runHook(link, pre({ conversationId: CONV_2, artifactDirectoryPath: join(root, "artifacts") }), env);
	assert.equal(invoked.status, 0, invoked.stderr);
	assert.equal(invoked.stdout.trim(), "{}");
	assert.ok(Date.now() - t0 < 10_000);
	const preSeq = readFileSync(ttyFile, "utf8");
	const preTime = Number(/;pid=31337:time=(\d+):/.exec(preSeq)?.[1]);
	assert.equal(preSeq, formatOsc7577({ pid: 31337, time: preTime, argv: ["agy", "--conversation", CONV_2], cwd: "/work/dotfiles", token: TEST_TOKEN }));

	let renames: string[] = [];
	for (let i = 0; i < 100 && renames.length < 3; i++) {
		await new Promise((r) => setTimeout(r, 100));
		renames = existsSync(log) ? readFileSync(log, "utf8").split("\n").filter((l) => l.includes(" rename ")) : [];
	}
	assert.deepEqual(renames.map((l) => l.replace(/^--autostart=false --timeout 2s /, "")), [
		"block rename -s session:9 block:9 fix-the-rex",
		"window rename -s session:9 window:9 Fix The Rex Namer",
		"session rename session:9 Fix The Rex Namer",
	]);
	assert.ok(existsSync(join(root, "state/rex-namer/sessions/session_9.json")), "the shared claim marker was taken");
});

test("on a custom Rex server that sets no REX_SERVER, the detached namer still finds the pane", async () => {
	const root = mkdtempSync(join(tmpdir(), "agy-rex-server-"));
	const link = join(root, "hooks/agy-rex-hook.ts");
	mkdirSync(dirname(link), { recursive: true });
	symlinkSync(HOOK, link);
	const server = "unix:///tmp/custom-rex/server.sock";
	const { bin, log } = fakeRexDir(root, server);
	const psDir = join(root, "psbin");
	mkdirSync(psDir, { recursive: true });
	writeFileSync(join(psDir, "ps"), `#!/bin/sh
pid=""
while [ $# -gt 0 ]; do [ "$1" = "-p" ] && pid="$2"; shift; done
if [ "$pid" = "4000" ]; then printf '    1 /Users/x/Library/Application Support/Rex Server.app/Contents/MacOS/rex --autostart=false server run --listen ${server} --state-dir /tmp/custom-rex\n'
else printf ' 4000 -zsh\n'; fi
`);
	chmodSync(join(psDir, "ps"), 0o755);
	const env = {
		PATH: `${psDir}:${process.env.PATH ?? ""}`,
		HOME: join(root, "home"),
		XDG_STATE_HOME: join(root, "state"),
		REX_BLOCK: "block:9",
		REX_BIN_DIR: bin,
		AGY_REX_HOOK_AGY_PID: "31337",
		PI_REX_NAMER_URL: "http://127.0.0.1:9",
	};
	const invoked = runHook(link, pre({ artifactDirectoryPath: join(root, "artifacts") }), env);
	assert.equal(invoked.status, 0, invoked.stderr);
	assert.equal(invoked.stdout.trim(), "{}");
	let renames: string[] = [];
	for (let i = 0; i < 100 && renames.length < 3; i++) {
		await new Promise((r) => setTimeout(r, 100));
		renames = existsSync(log) ? readFileSync(log, "utf8").split("\n").filter((l) => l.includes(" rename ")) : [];
	}
	assert.deepEqual(renames.map((l) => l.replace(/^--autostart=false --timeout 2s /, "")), [
		"block rename -s session:9 block:9 fix-the-rex",
		"window rename -s session:9 window:9 Fix The Rex Namer",
		"session rename session:9 Fix The Rex Namer",
	]);
});

test("run with AGENT_HOOKS_DISABLE=1, the hook prints {} and touches nothing", () => {
	const root = mkdtempSync(join(tmpdir(), "agy-rex-off-"));
	const ttyFile = join(root, "fake-tty");
	writeFileSync(ttyFile, "");
	const result = runHook(HOOK, start(), {
		HOME: join(root, "home"),
		XDG_STATE_HOME: join(root, "state"),
		AGENT_HOOKS_DISABLE: "1",
		OSC7577_TOKEN: TEST_TOKEN,
		AGY_REX_HOOK_AGY_PID: "5",
		AGY_REX_HOOK_TTY: ttyFile,
	});
	assert.equal(result.status, 0);
	assert.equal(result.stdout.trim(), "{}");
	assert.equal(readFileSync(ttyFile, "utf8"), "");
	assert.equal(existsSync(join(root, "state")), false);
});

test("malformed input still gets {} and exit 0", () => {
	const root = mkdtempSync(join(tmpdir(), "agy-rex-bad-"));
	const result = spawnSync(process.execPath, [HOOK, "--event", "PreInvocation"], { input: "not json", env: { PATH: process.env.PATH ?? "", HOME: root }, encoding: "utf8" });
	assert.equal(result.status, 0);
	assert.equal(result.stdout.trim(), "{}");
});
