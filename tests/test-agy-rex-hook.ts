// Tests for dot-agents/hooks/agy-rex-hook.ts (the Antigravity CLI's Rex briefing, naming and
// restore record) and the claim markers it shares with Pi through dot-agents/lib/rex-namer.ts.
// Run: node --test tests/test-agy-rex-hook.ts
import { test } from "node:test";
import assert from "node:assert/strict";
import { spawnSync } from "node:child_process";
import { chmodSync, existsSync, mkdirSync, mkdtempSync, readFileSync, statSync, symlinkSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { dirname, join, resolve } from "node:path";
import { fileURLToPath } from "node:url";
import { findAgyPid, firedMarker, handle, readRecord, sessionsDir, type Deps, type HookEvent } from "../dot-agents/hooks/agy-rex-hook.ts";
import { claimsDir, fileClaims, legacyClaimsDir, namerSettings, renameRule } from "../dot-agents/lib/rex-namer.ts";

const REPO = resolve(dirname(fileURLToPath(import.meta.url)), "..");
const HOOK = join(REPO, "dot-agents/hooks/agy-rex-hook.ts");

function home() {
	const root = mkdtempSync(join(tmpdir(), "agy-rex-hook-"));
	return { root, env: { HOME: join(root, "home"), XDG_STATE_HOME: join(root, "state") } as NodeJS.ProcessEnv };
}

function deps(env: NodeJS.ProcessEnv, pid: number | null = 4242) {
	const rexCalls: string[][] = [];
	const launches: string[][] = [];
	const rexEnvs: NodeJS.ProcessEnv[] = [];
	const launchEnvs: NodeJS.ProcessEnv[] = [];
	const d: Deps = {
		env,
		agyPid: () => pid ?? undefined,
		rex: async (args, e) => (rexCalls.push(args), rexEnvs.push(e), "You're running in a Rex terminal.\n\nThe Rex setup for this agent is out of date. Run it.\n"),
		launch: (args, e) => void (launches.push(args), launchEnvs.push(e)),
		// No real process walk in unit tests.
		rexServer: () => undefined,
	};
	return { d, rexCalls, launches, rexEnvs, launchEnvs };
}

const start = (extra: Partial<HookEvent> = {}): HookEvent => ({ hookEventName: "SessionStart", conversationId: "conv-1", cwd: "/work/dotfiles", ...extra });
const pre = (extra: Partial<HookEvent> = {}): HookEvent => ({ hookEventName: "PreInvocation", conversationId: "conv-1", cwd: "/work/dotfiles", invocationNum: 0, initialNumSteps: 1, lastUserInput: "fix the rex namer", ...extra });

test("AGENT_HOOKS_DISABLE=1 is a no-op for every event", async () => {
	const { env } = home();
	const { d, rexCalls, launches } = deps({ ...env, REX_BLOCK: "block:1", AGENT_HOOKS_DISABLE: "1" });
	assert.deepEqual(await handle(start(), d), {});
	assert.deepEqual(await handle(pre({ artifactDirectoryPath: join(env.HOME!, "a") }), d), {});
	assert.deepEqual(rexCalls, []);
	assert.deepEqual(launches, []);
	assert.equal(existsSync(sessionsDir(env)), false);
});

test("SessionStart in Rex injects Rex's briefing and the naming rule, in strict protojson", async () => {
	const { env } = home();
	const { d, rexCalls } = deps({ ...env, REX_BLOCK: "block:1" });
	const out = await handle(start(), d);
	assert.deepEqual(Object.keys(out), ["injectSteps"]);
	const steps = out.injectSteps as any[];
	assert.equal(steps.length, 1);
	assert.deepEqual(Object.keys(steps[0]), ["systemMessage"]);
	assert.deepEqual(Object.keys(steps[0].systemMessage), ["systemMessage"]);
	assert.equal(steps[0].systemMessage.systemMessage, `You're running in a Rex terminal.\n\n${renameRule}`);
	assert.deepEqual(rexCalls, [["__internal", "session-start", "--agent", "agy", "--feature-session-naming=false"]]);
});

test("SessionStart writes the restore record, private and atomic", async () => {
	const { env } = home();
	const { d } = deps({ ...env, REX_BLOCK: "block:1" });
	await handle(start(), d);
	const dir = sessionsDir(env);
	assert.equal(dir, join(env.XDG_STATE_HOME!, "rex-agent-sessions/agy"));
	assert.equal(statSync(dir).mode & 0o777, 0o700);
	assert.equal(statSync(join(dir, "4242.json")).mode & 0o777, 0o600);
	const record = readRecord(4242, env)!;
	assert.deepEqual(Object.keys(record).sort(), ["agent", "conversation_id", "cwd", "pid", "rex_block", "schema_version", "updated_at"]);
	assert.deepEqual({ ...record, updated_at: "" }, { schema_version: 1, agent: "agy", pid: 4242, conversation_id: "conv-1", cwd: "/work/dotfiles", rex_block: "block:1", updated_at: "" });
});

test("outside Rex, SessionStart injects nothing but still records the conversation", async () => {
	const { env } = home();
	const { d, rexCalls } = deps(env);
	assert.deepEqual(await handle(start(), d), {});
	assert.deepEqual(rexCalls, []);
	assert.equal(readRecord(4242, env)?.conversation_id, "conv-1");
});

test("without an agy process above the hook, no record is written", async () => {
	const { env } = home();
	const { d } = deps(env, null);
	await handle(start(), d);
	assert.equal(existsSync(sessionsDir(env)), false);
});

test("PI_REX_NO_RENAME=1 skips the briefing and the naming, and keeps the record", async () => {
	const { env } = home();
	const { d, rexCalls, launches } = deps({ ...env, REX_BLOCK: "block:1", PI_REX_NO_RENAME: "1" });
	assert.deepEqual(await handle(start(), d), {});
	assert.deepEqual(await handle(pre({ artifactDirectoryPath: join(env.HOME!, "a") }), d), {});
	assert.deepEqual(rexCalls, []);
	assert.deepEqual(launches, []);
	assert.equal(readRecord(4242, env)?.conversation_id, "conv-1");
});

test("PreInvocation re-records the conversation after /resume switches it", async () => {
	const { env } = home();
	const { d } = deps({ ...env, REX_BLOCK: "block:1" });
	await handle(start(), d);
	assert.deepEqual(await handle(pre({ conversationId: "conv-2", invocationNum: 3 }), d), {});
	assert.equal(readRecord(4242, env)?.conversation_id, "conv-2");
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

test("the agy process is the nearest ancestor named agy or antigravity-cli", () => {
	const tree: Record<number, { ppid: number; comm: string }> = {
		900: { ppid: 800, comm: "sh" },
		800: { ppid: 700, comm: "/Applications/Antigravity.app/bin/agy" },
		700: { ppid: 1, comm: "zsh" },
		600: { ppid: 500, comm: "sh" },
		500: { ppid: 1, comm: "antigravity-cli" },
		300: { ppid: 200, comm: "sh" },
		200: { ppid: 1, comm: "zsh" },
	};
	const lookup = (pid: number) => tree[pid];
	assert.equal(findAgyPid(900, lookup, {}), 800);
	assert.equal(findAgyPid(600, lookup, {}), 500);
	assert.equal(findAgyPid(300, lookup, {}), undefined);
	assert.equal(findAgyPid(42, lookup, {}), undefined);
	assert.equal(findAgyPid(900, lookup, { AGY_REX_HOOK_AGY_PID: "77" }), 77);
});

test("claim markers are shared with Pi's legacy directory, both ways", () => {
	const { env } = home();
	const agy = fileClaims(undefined, undefined, env);
	assert.equal(claimsDir(env), join(env.XDG_STATE_HOME!, "rex-namer/sessions"));
	// A session Pi named before the move is never named again.
	mkdirSync(legacyClaimsDir(env), { recursive: true });
	writeFileSync(join(legacyClaimsDir(env), "session_1.json"), "{}");
	assert.equal(agy.has("session:1"), true);
	assert.equal(agy.take("session:1", "Agy Name"), false);
	// A session agy names is seen by a Pi using the same default claims.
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

// End to end: the hook as the CLI runs it, through a symlink, with a fake rex on REX_BIN_DIR.
// With `server`, the fake rex answers `session inspect` only when REX_SERVER names that server,
// as a custom `rex server run --listen` server's panes need.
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

test("run through a symlink, the hook prints protojson, records the pane and names it in the background", async () => {
	const root = mkdtempSync(join(tmpdir(), "agy-rex-e2e-"));
	const link = join(root, "hooks/agy-rex-hook.ts");
	mkdirSync(dirname(link), { recursive: true });
	symlinkSync(HOOK, link);
	const { bin, log } = fakeRexDir(root);
	const env = {
		HOME: join(root, "home"),
		XDG_STATE_HOME: join(root, "state"),
		REX_BLOCK: "block:9",
		REX_BIN_DIR: bin,
		AGY_REX_HOOK_AGY_PID: "31337",
		// Nothing listens on port 9, so the namer falls back to the request's words at once.
		PI_REX_NAMER_URL: "http://127.0.0.1:9",
	};
	const started = runHook(link, start({ cwd: "/work/dotfiles" }), env);
	assert.equal(started.status, 0, started.stderr);
	const out = JSON.parse(started.stdout);
	assert.equal(out.injectSteps[0].systemMessage.systemMessage, `You're running in a Rex terminal.\n\n${renameRule}`);
	const recordPath = join(root, "state/rex-agent-sessions/agy/31337.json");
	assert.equal(statSync(recordPath).mode & 0o777, 0o600);
	assert.equal(JSON.parse(readFileSync(recordPath, "utf8")).conversation_id, "conv-1");

	const t0 = Date.now();
	const invoked = runHook(link, pre({ artifactDirectoryPath: join(root, "artifacts") }), env);
	assert.equal(invoked.status, 0, invoked.stderr);
	assert.equal(invoked.stdout.trim(), "{}");
	assert.ok(Date.now() - t0 < 10_000);
	// The detached namer renames the pane, tab and session through the fake rex.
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
	// A fake ps: the hook's parent is a login shell under a custom Rex server.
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
	const result = runHook(HOOK, start(), { HOME: join(root, "home"), XDG_STATE_HOME: join(root, "state"), AGENT_HOOKS_DISABLE: "1", AGY_REX_HOOK_AGY_PID: "5" });
	assert.equal(result.status, 0);
	assert.equal(result.stdout.trim(), "{}");
	assert.equal(existsSync(join(root, "state")), false);
});

test("malformed input still gets {} and exit 0", () => {
	const root = mkdtempSync(join(tmpdir(), "agy-rex-bad-"));
	const result = spawnSync(process.execPath, [HOOK, "--event", "PreInvocation"], { input: "not json", env: { PATH: process.env.PATH ?? "", HOME: root }, encoding: "utf8" });
	assert.equal(result.status, 0);
	assert.equal(result.stdout.trim(), "{}");
});
