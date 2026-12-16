// dot-agents/agent-config.json loads, validates strictly and resolves through symlinks and overrides.
// Run: node --test tests/test-agent-config.ts
import assert from "node:assert/strict";
import { spawnSync } from "node:child_process";
import { mkdirSync, mkdtempSync, readFileSync, realpathSync, rmSync, symlinkSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { join, resolve } from "node:path";
import { test } from "node:test";
import {
	type AgentConfig,
	defaultConfigPath,
	getClassifier,
	getImplementer,
	getNamer,
	getPrimaryHarness,
	getReviewers,
	loadAgentConfig,
	validateAgentConfig,
} from "../dot-agents/lib/agent-config.ts";

const REPO = realpathSync(join(import.meta.dirname, ".."));
const LIB = join(REPO, "dot-agents", "lib");
const CONFIG = join(REPO, "dot-agents", "agent-config.json");
const REAL = JSON.parse(readFileSync(CONFIG, "utf8")) as AgentConfig;

function scratch(t: { after: (fn: () => void) => void }) {
	const root = realpathSync(mkdtempSync(join(tmpdir(), "agent-config-")));
	t.after(() => rmSync(root, { recursive: true, force: true }));
	return root;
}

function write(root: string, data: unknown, name = "config.json") {
	const path = join(root, name);
	writeFileSync(path, typeof data === "string" ? data : JSON.stringify(data));
	return path;
}

function rejects(t: { after: (fn: () => void) => void }, mutate: (d: any) => void, message: RegExp) {
	const data = structuredClone(REAL);
	mutate(data);
	assert.throws(() => loadAgentConfig(write(scratch(t), data)), message);
}

test("the repository config loads with every role", () => {
	const config = loadAgentConfig(undefined, {});
	assert.equal(config.schema_version, 1);
	assert.equal(getPrimaryHarness(config), "agy");
	assert.deepEqual(getImplementer(config), {
		harness: "pi",
		model: "claude-code/claude-opus-5-5",
		thinking: "medium",
		requires_claude_capacity: true,
	});
	const reviewers = getReviewers(config);
	assert.deepEqual(Object.keys(reviewers).sort(), ["neon", "opus"]);
	assert.deepEqual(reviewers.opus, {
		harness: "pi",
		surface: "rex",
		model: "claude-code/claude-opus-5-5",
		thinking: "high",
		model_match: "claude-opus",
		requires_claude_capacity: true,
	});
	assert.deepEqual(reviewers.neon, {
		harness: "agy",
		surface: "headless",
		model: "gemini-4-neon-high",
		thinking: "high",
		mode: "auto",
		model_match: "gemini-4-neon",
		requires_claude_capacity: false,
	});
	assert.deepEqual(getNamer(config), {
		provider: "ollama",
		url: "http://127.0.0.1:11434",
		model: "qwen4-35b-a3b-obliterated:mxfp8",
	});
	assert.deepEqual(getClassifier(config), { provider: "typesafe", model: "jev-latest" });
});

test("helpers load the repository config when none is passed", () => {
	assert.equal(getPrimaryHarness(undefined, {}), "agy");
	assert.ok("opus" in getReviewers(undefined, {}));
	assert.equal(getImplementer(undefined, {}).harness, "pi");
});

test("the default path is beside the lib directory, and an empty override is ignored", () => {
	assert.equal(defaultConfigPath({}), CONFIG);
	assert.equal(defaultConfigPath({ AGENT_CONFIG_PATH: "" }), CONFIG);
});

test("AGENT_CONFIG_PATH overrides the repository config", (t) => {
	const data = structuredClone(REAL);
	data.primary_harness = "pi";
	const path = write(scratch(t), data);
	const env = { AGENT_CONFIG_PATH: path };
	assert.equal(defaultConfigPath(env), path);
	assert.equal(getPrimaryHarness(undefined, env), "pi");
});

test("an explicit path wins over AGENT_CONFIG_PATH", (t) => {
	const root = scratch(t);
	const data = structuredClone(REAL);
	data.primary_harness = "hermes";
	const explicit = write(root, data);
	const env = { AGENT_CONFIG_PATH: join(root, "missing.json") };
	assert.equal(loadAgentConfig(explicit, env).primary_harness, "hermes");
});

test("a symlinked module still finds the repository config", (t) => {
	const linked = join(scratch(t), "elsewhere", "lib");
	mkdirSync(linked, { recursive: true });
	symlinkSync(join(LIB, "agent-config.ts"), join(linked, "agent-config.ts"));
	const script = `import { defaultConfigPath } from ${JSON.stringify(join(linked, "agent-config.ts"))}; console.log(defaultConfigPath({}));`;
	const result = spawnSync(process.execPath, ["--input-type=module", "-e", script], { encoding: "utf8" });
	assert.equal(result.status, 0, result.stderr);
	assert.equal(result.stdout.trim(), CONFIG);
});

test("a missing file is an error, not a fallback", (t) => {
	const missing = join(scratch(t), "missing.json");
	assert.throws(() => loadAgentConfig(missing), /not found/);
	assert.throws(() => loadAgentConfig(undefined, { AGENT_CONFIG_PATH: missing }), /not found/);
});

test("invalid JSON is rejected", (t) => {
	assert.throws(() => loadAgentConfig(write(scratch(t), "{")), /not valid JSON/);
});

test("a wrong schema_version is rejected", (t) => {
	rejects(t, (d) => (d.schema_version = 2), /schema_version/);
	rejects(t, (d) => (d.schema_version = "1"), /schema_version/);
	rejects(t, (d) => delete d.schema_version, /schema_version/);
});

test("an unknown harness is rejected", (t) => {
	rejects(t, (d) => (d.primary_harness = "codex"), /primary_harness/);
	rejects(t, (d) => (d.roles.implementer.harness = "cursor"), /implementer\.harness/);
	rejects(t, (d) => (d.roles.reviewers.opus.harness = ""), /opus\.harness/);
});

test("an unknown surface is rejected", (t) => {
	rejects(t, (d) => (d.roles.reviewers.neon.surface = "tmux"), /neon\.surface/);
	rejects(t, (d) => delete d.roles.reviewers.opus.surface, /opus\.surface/);
});

test("missing required fields are rejected", (t) => {
	rejects(t, (d) => delete d.roles, /roles must be an object/);
	rejects(t, (d) => delete d.roles.implementer, /roles\.implementer/);
	rejects(t, (d) => (d.roles.reviewers = {}), /at least one reviewer/);
	rejects(t, (d) => delete d.roles.namer, /roles\.namer/);
	rejects(t, (d) => delete d.roles.namer.url, /namer\.url/);
	rejects(t, (d) => delete d.roles.classifier, /roles\.classifier/);
	rejects(t, (d) => delete d.roles.reviewers.opus.requires_claude_capacity, /requires_claude_capacity/);
	rejects(t, (d) => (d.roles.implementer.requires_claude_capacity = "yes"), /requires_claude_capacity/);
	rejects(t, (d) => (d.roles.reviewers.neon.mode = ""), /neon\.mode/);
});

test("empty model strings are rejected", (t) => {
	rejects(t, (d) => (d.roles.implementer.model = ""), /implementer\.model/);
	rejects(t, (d) => (d.roles.reviewers.opus.model = "  "), /opus\.model/);
	rejects(t, (d) => (d.roles.reviewers.neon.model_match = ""), /neon\.model_match/);
	rejects(t, (d) => (d.roles.classifier.model = ""), /classifier\.model/);
});

test("unknown keys are rejected at every level", (t) => {
	rejects(t, (d) => (d.extra = 1), /agent config has unknown keys: extra/);
	rejects(t, (d) => (d.roles.planner = {}), /roles has unknown keys: planner/);
	rejects(t, (d) => (d.roles.implementer.surface = "rex"), /implementer has unknown keys/);
	rejects(t, (d) => (d.roles.reviewers.neon.mdoe = "auto"), /neon has unknown keys: mdoe/);
	rejects(t, (d) => (d.roles.namer.keep_alive = "1m"), /namer has unknown keys/);
	rejects(t, (d) => (d.roles.classifier.url = "x"), /classifier has unknown keys/);
});

test("empty reviewer names are rejected", (t) => {
	for (const name of ["", "   "]) {
		rejects(t, (d) => (d.roles.reviewers[name] = d.roles.reviewers.opus), /reviewers names must be non-empty/);
	}
});

test("a leading ~ is expanded from HOME in the override and an explicit path", (t) => {
	const home = join(scratch(t), "home");
	mkdirSync(join(home, "cfg"), { recursive: true });
	const data = structuredClone(REAL);
	data.primary_harness = "claude";
	writeFileSync(join(home, "cfg", "agent.json"), JSON.stringify(data));
	const env = { HOME: home, AGENT_CONFIG_PATH: "~/cfg/agent.json" };
	assert.equal(defaultConfigPath(env), join(home, "cfg", "agent.json"));
	assert.equal(getPrimaryHarness(undefined, env), "claude");
	assert.equal(loadAgentConfig("~/cfg/agent.json", { HOME: home }).primary_harness, "claude");
});

test("a relative override is made absolute", () => {
	assert.equal(defaultConfigPath({ AGENT_CONFIG_PATH: "cfg/agent.json" }), resolve("cfg/agent.json"));
});

test("a typed reviewer with mode undefined validates; null and empty mode do not", () => {
	const data = structuredClone(REAL);
	data.roles.reviewers.opus = { ...data.roles.reviewers.opus, mode: undefined };
	assert.doesNotThrow(() => validateAgentConfig(data));
	for (const mode of [null, ""]) {
		const bad = structuredClone(REAL) as any;
		bad.roles.reviewers.neon.mode = mode;
		assert.throws(() => validateAgentConfig(bad), /neon\.mode/);
	}
});

test("invalid UTF-8 is unreadable, and a UTF-8 BOM is rejected", (t) => {
	const root = scratch(t);
	const text = JSON.stringify(REAL).replace('"jev-latest"', '"jev-@"');
	const bytes = Buffer.from(text, "utf8");
	bytes[bytes.indexOf("jev-@") + 4] = 0xff;
	const bad = join(root, "latin1.json");
	writeFileSync(bad, bytes);
	assert.throws(() => loadAgentConfig(bad), (error: Error) => error.message.startsWith(`agent config unreadable: ${bad}: `));
	const bom = join(root, "bom.json");
	writeFileSync(bom, Buffer.concat([Buffer.from([0xef, 0xbb, 0xbf]), Buffer.from(JSON.stringify(REAL), "utf8")]));
	assert.throws(() => loadAgentConfig(bom), (error: Error) => error.message.startsWith(`agent config is not valid JSON: ${bom}: `));
});

test("helpers validate a config passed to them", () => {
	const data = structuredClone(REAL) as any;
	data.roles.reviewers.opus.surface = "tab";
	assert.throws(() => getReviewers(data), /surface/);
});
