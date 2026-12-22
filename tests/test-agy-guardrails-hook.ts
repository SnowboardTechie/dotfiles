// Tests for dot-agents/hooks/agy-guardrails-hook.ts (the Antigravity CLI's PostToolUse and Stop guardrails).
// Run: node --test tests/test-agy-guardrails-hook.ts
import { test } from "node:test";
import assert from "node:assert/strict";
import { spawnSync } from "node:child_process";
import { existsSync, mkdirSync, mkdtempSync, readFileSync, realpathSync, rmSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { dirname, join, resolve } from "node:path";
import { fileURLToPath } from "node:url";
import { handle, readTranscript, type HookOutput } from "../dot-agents/hooks/agy-guardrails-hook.ts";
import { classifyWithTypeSafe, readTypeSafeApiKey } from "../dot-agents/lib/vault-capture-core.ts";

const repo = resolve(dirname(fileURLToPath(import.meta.url)), "..");
const hookFile = join(repo, "dot-agents", "hooks", "agy-guardrails-hook.ts");

const VERIFY = `python3 ~/.agents/skills/pr-self-review/scripts/check_self_review.py --state-dir "$S" --worktree "$W" --base origin/main`;
const CREATE = `gh pr create --draft --base main --title "Add x" --body-file "$S/pr-body.md"`;
const START = `"$REX" window new "Tab" --focus=false --keep-open -c "$W" --json -- pi --session-id "$UUID" "@$S/prompt.md"`;
const WAIT = `~/.agents/skills/coding-agent-handoff-supervision/scripts/rex_wait.sh "$T" "$S/completion-report.md" 3300`;
const RUNNER = `python3 "$HOME/.agents/skills/pr-self-review/scripts/dual_review_runner.py"`;
const LONG_ANSWER =
	"Checked .git/config and confirmed extensions.worktreeconfig bumped core.repositoryformatversion to 1, which makes tea reject the repository and p10k gitstatusd silently drop the git segment. Unsetting extensions.worktreeConfig and resetting the format version to 0 fixes both.";

/** A throwaway home with a workspace that has a `vault/`, an artifact directory and a transcript directory. */
function sandbox() {
	const root = realpathSync(mkdtempSync(join(tmpdir(), "agy-guardrails-test-")));
	const home = join(root, "home");
	const ws = join(home, "code", "alpha-workspace");
	const vault = join(ws, "vault");
	const repoDir = join(ws, "repos", "app");
	const artifacts = join(root, "brain", "conv-1");
	const logs = join(artifacts, ".system_generated", "logs");
	mkdirSync(vault, { recursive: true });
	mkdirSync(repoDir, { recursive: true });
	mkdirSync(logs, { recursive: true });
	const transcript = join(logs, "transcript.jsonl");
	writeFileSync(transcript, "");
	const noVault = join(root, "elsewhere");
	mkdirSync(noVault, { recursive: true });
	return { root, home, ws, vault, repoDir, artifacts, transcript, noVault, cleanup: () => rmSync(root, { recursive: true, force: true }) };
}

type Box = ReturnType<typeof sandbox>;

/** A copy of the repository's agent config with each reviewer's surface set explicitly. */
function configFixture(box: Box, surfaces: Record<string, "rex" | "headless">): string {
	const config = JSON.parse(readFileSync(join(repo, "dot-agents", "agent-config.json"), "utf8"));
	const template = Object.values<any>(config.roles.reviewers)[0];
	config.roles.reviewers = Object.fromEntries(Object.entries(surfaces).map(([name, surface]) => [name, { ...template, surface }]));
	const path = join(box.root, `agent-config-${Object.values(surfaces).join("-")}.json`);
	writeFileSync(path, JSON.stringify(config));
	return path;
}

function common(box: Box, extra: Record<string, unknown> = {}) {
	return {
		conversationId: "conv-1",
		workspacePaths: [box.repoDir],
		transcriptPath: box.transcript,
		artifactDirectoryPath: box.artifacts,
		modelName: "gemini-4-neon",
		lastUserInput: "do the thing",
		cwd: box.repoDir,
		...extra,
	};
}

const post = (box: Box, name: string, args: Record<string, unknown>, extra: Record<string, unknown> = {}) => ({
	...common(box),
	hookEventName: "PostToolUse",
	toolCall: { id: "t1", name, args },
	stepIdx: 3,
	error: "",
	...extra,
});
const run = (box: Box, command: string, extra: Record<string, unknown> = {}) => post(box, "run_command", { CommandLine: command }, extra);
const stop = (box: Box, extra: Record<string, unknown> = {}) => ({
	...common(box),
	hookEventName: "Stop",
	executionNum: 1,
	terminationReason: "NO_TOOL_CALL",
	error: "",
	fullyIdle: true,
	continuationActive: false,
	...extra,
});

const statePath = (box: Box) => join(box.artifacts, "scratch", ".guardrails-state.json");
const state = (box: Box) => JSON.parse(readFileSync(statePath(box), "utf8"));

/** Every response must be strict protojson for its event: only these keys, with these types. */
function assertProtojson(event: string, out: HookOutput) {
	if (event === "PostToolUse") {
		assert.deepEqual(out, {});
		return;
	}
	const keys = Object.keys(out).sort();
	const decision = (out as any).decision;
	if (decision === "allow") assert.deepEqual(keys, ["decision"]);
	else {
		assert.equal(decision, "continue");
		assert.deepEqual(keys, ["decision", "reason"]);
		assert.equal(typeof (out as any).reason, "string");
		assert.ok((out as any).reason.length > 0);
	}
}

function writeTranscript(box: Box, rows: any[], file = box.transcript) {
	writeFileSync(file, rows.map((r) => JSON.stringify(r)).join("\n") + "\n");
}

const noFetch: typeof fetch = async () => {
	throw new Error("TypeSafe must not be called");
};

/** Runs the hook with no TypeSafe key and no network unless a test provides them. */
async function hook(box: Box, input: any, env: Record<string, string> = {}, fetchImpl: typeof fetch = noFetch, timeoutMs?: number) {
	const out = await handle(input, { env: { HOME: box.home, AGENT_CONFIG_PATH: join(repo, "dot-agents", "agent-config.json"), ...env }, homeDir: box.home, fetch: fetchImpl, timeoutMs });
	assertProtojson(input.hookEventName, out);
	return out as any;
}

function answers(durable: number, resting: number, adopted: number) {
	return {
		durable_knowledge: { type: "noul", noul: durable },
		resting_point: { type: "noul", noul: resting },
		adopted_or_verified: { type: "noul", noul: adopted },
	};
}

function mockTypeSafe(reply: (body: any) => any = () => ({ answers: answers(0.9, 0.9, 0.9) })) {
	const calls: { url: string; init: any; body: any }[] = [];
	const fetchImpl = (async (url: any, init: any) => {
		const body = JSON.parse(init.body);
		calls.push({ url: String(url), init, body });
		const r = reply(body);
		if (r instanceof Response) return r;
		return new Response(JSON.stringify(r), { status: 200, headers: { "Content-Type": "application/json" } });
	}) as typeof fetch;
	return { fetchImpl, calls };
}

const restingExchange = (box: Box) =>
	writeTranscript(box, [
		{ type: "USER_INPUT", content: "Why does tea refuse the repo?" },
		{ type: "GENERIC", content: "ran git config" },
		{ type: "PLANNER_RESPONSE", content: LONG_ANSWER },
	]);

test("AGENT_HOOKS_DISABLE=1 is an immediate no-op for both events", async () => {
	const box = sandbox();
	try {
		assert.deepEqual(await hook(box, run(box, CREATE), { AGENT_HOOKS_DISABLE: "1" }), {});
		assert.deepEqual(await hook(box, stop(box), { AGENT_HOOKS_DISABLE: "1" }), { decision: "allow" });
		assert.ok(!existsSync(statePath(box)), "no state written");
	} finally {
		box.cleanup();
	}
});

test("PostToolUse tracks the self-review pass, its reset by a commit and PRs created without it", async () => {
	const box = sandbox();
	try {
		await hook(box, run(box, VERIFY));
		assert.equal(state(box).selfReviewPassed, true);
		await hook(box, run(box, CREATE));
		assert.equal(state(box).prCreatedUnchecked, false, "created after a pass");
		await hook(box, run(box, `git add -A && git commit -m "Fix"`));
		assert.equal(state(box).selfReviewPassed, false, "a commit makes the pass stale");
		await hook(box, run(box, CREATE));
		assert.equal(state(box).prCreatedUnchecked, true);
	} finally {
		box.cleanup();
	}
});

test("PostToolUse ignores failed tool calls", async () => {
	const box = sandbox();
	try {
		await hook(box, run(box, VERIFY, { error: "exit status 1" }));
		assert.equal(state(box).selfReviewPassed, false, "a failing verifier is no pass");
		await hook(box, run(box, CREATE, { error: "exit status 1" }));
		assert.equal(state(box).prCreatedUnchecked, false, "a failed create made no PR");
		await hook(box, run(box, START, { error: "exit status 1" }));
		assert.equal(state(box).backgroundAgentUnwatched, false);
		await hook(box, post(box, "write_file", { Path: join(box.vault, "x.md") }, { error: "permission denied" }));
		assert.equal(state(box).vaultTouched, false);
		await hook(box, run(box, VERIFY));
		await hook(box, run(box, `git commit -m x`, { error: "exit status 1" }));
		assert.equal(state(box).selfReviewPassed, true, "a failed commit leaves the pass current");
	} finally {
		box.cleanup();
	}
});

test("PostToolUse tracks background agents: Rex launches and Rex reviewers set the flag, rex_wait.sh and headless reviewers don't", async () => {
	const box = sandbox();
	try {
		await hook(box, run(box, START));
		assert.equal(state(box).backgroundAgentUnwatched, true);
		await hook(box, run(box, WAIT));
		assert.equal(state(box).backgroundAgentUnwatched, false, "a watch clears it");
		const config = { AGENT_CONFIG_PATH: configFixture(box, { opus: "rex", neon: "headless" }) };
		await hook(box, run(box, `${RUNNER} launch --reviewer neon --worktree w --prompt-file p --report-file r --identity-file i --name pr-12-neon`), config);
		assert.equal(state(box).backgroundAgentUnwatched, false, "neon is headless in this config");
		await hook(box, run(box, `${RUNNER} launch --reviewer opus --worktree w --prompt-file p --report-file r --identity-file i --name pr-12-opus`), config);
		assert.equal(state(box).backgroundAgentUnwatched, true, "opus is in a Rex pane");
		await hook(box, run(box, WAIT));
		const flipped = { AGENT_CONFIG_PATH: configFixture(box, { opus: "headless", neon: "rex" }) };
		await hook(box, run(box, `${RUNNER} launch --reviewer opus --name pr-12-opus`), flipped);
		assert.equal(state(box).backgroundAgentUnwatched, false, "opus is headless in the flipped config");
		await hook(box, run(box, `${RUNNER} launch --reviewer neon --name pr-12-neon`), flipped);
		assert.equal(state(box).backgroundAgentUnwatched, true, "neon is in a Rex pane in the flipped config");
	} finally {
		box.cleanup();
	}
});

test("PostToolUse notices write_file and edit_file inside the workspace vault only", async () => {
	const box = sandbox();
	try {
		await hook(box, post(box, "write_file", { Path: join(box.repoDir, "src", "a.ts") }));
		assert.equal(state(box).vaultTouched, false);
		await hook(box, post(box, "edit_file", { Path: join(box.vault, "INDEX.md") }));
		assert.equal(state(box).vaultTouched, true);
	} finally {
		box.cleanup();
	}
	const box2 = sandbox();
	try {
		await hook(box2, post(box2, "write_file", { Path: join(box2.vault, "decisions", "new.md") }));
		assert.equal(state(box2).vaultTouched, true, "a new file in the vault");
	} finally {
		box2.cleanup();
	}
});

test("Stop allows when the model didn't stop normally or a continuation is running", async () => {
	const box = sandbox();
	try {
		await hook(box, run(box, CREATE));
		assert.deepEqual(await hook(box, stop(box, { terminationReason: "MAX_STEPS" })), { decision: "allow" });
		assert.deepEqual(await hook(box, stop(box, { continuationActive: true })), { decision: "allow" });
		assert.equal((await hook(box, stop(box))).decision, "continue", "the reminder is still owed");
	} finally {
		box.cleanup();
	}
});

test("Stop asks for a watch only once all background tasks are idle, and only once per prompt", async () => {
	const box = sandbox();
	try {
		await hook(box, run(box, START));
		assert.deepEqual(await hook(box, stop(box, { fullyIdle: false })), { decision: "allow" }, "a background run_command is the watch");
		const r = await hook(box, stop(box, { fullyIdle: true }));
		assert.equal(r.decision, "continue");
		assert.match(r.reason, /rex_wait\.sh/);
		assert.match(r.reason, /background run_command/);
		assert.deepEqual(await hook(box, stop(box)), { decision: "allow" }, "never twice for one prompt");
		await hook(box, run(box, START, { lastUserInput: "next prompt" }));
		assert.equal((await hook(box, stop(box, { lastUserInput: "next prompt" }))).decision, "continue", "a new prompt resets");
	} finally {
		box.cleanup();
	}
});

test("Stop delivers every owed fast check in one continue, in order, and runs the vault check only when none fired", async () => {
	const box = sandbox();
	try {
		writeTranscript(box, [
			{ type: "USER_INPUT", content: "Why does tea refuse the repo?" },
			{ type: "PLANNER_RESPONSE", content: `${LONG_ANSWER} Fixed in #12.` },
		]);
		await hook(box, run(box, START));
		await hook(box, run(box, CREATE));
		const ts = mockTypeSafe();
		const env = { TYPESAFE_API_KEY: "test-key" };
		const first = await hook(box, stop(box), env, ts.fetchImpl);
		assert.match(first.reason, /rex_wait\.sh[\s\S]*check_self_review\.py[\s\S]*never links #12/);
		assert.equal(ts.calls.length, 0, "the vault check waits until nothing earlier fires");
		assert.deepEqual(await hook(box, stop(box, { continuationActive: true }), env, ts.fetchImpl), { decision: "allow" });
		const s = state(box);
		assert.equal(s.nudgedBackgroundWatch, true);
		assert.equal(s.nudgedSelfReview, true);
		assert.deepEqual(s.firedRules, ["bare-issue-reference"]);
		writeTranscript(box, [
			{ type: "USER_INPUT", content: "Why does tea refuse the repo?" },
			{ type: "PLANNER_RESPONSE", content: `${LONG_ANSWER} Fixed in #12.` },
			{ type: "PLANNER_RESPONSE", content: LONG_ANSWER },
		]);
		const later = await hook(box, stop(box), env, ts.fetchImpl);
		assert.match(later.reason, /workspace vault only/);
		assert.equal(ts.calls.length, 1);
		assert.deepEqual(await hook(box, stop(box), env, ts.fetchImpl), { decision: "allow" });
		assert.equal(ts.calls.length, 1, "classified once per prompt");
	} finally {
		box.cleanup();
	}
});

test("a Rex launch plus an unchecked PR: both reminders in one continue, then the continuation's stop is allowed", async () => {
	const box = sandbox();
	try {
		writeTranscript(box, [
			{ type: "USER_INPUT", step_index: 0, content: "do the thing" },
			{ type: "PLANNER_RESPONSE", step_index: 5, content: "Opened the pull request and started the reviewer." },
		]);
		await hook(box, run(box, START));
		await hook(box, run(box, CREATE));
		const first = await hook(box, stop(box, { cwd: box.noVault }));
		assert.equal(first.decision, "continue");
		assert.match(first.reason, /rex_wait\.sh/);
		assert.match(first.reason, /check_self_review\.py/);
		assert.deepEqual(await hook(box, stop(box, { cwd: box.noVault, continuationActive: true })), { decision: "allow" });
		assert.deepEqual(await hook(box, stop(box, { cwd: box.noVault })), { decision: "allow" }, "nothing owed is left behind");
	} finally {
		box.cleanup();
	}
});

test("two identical prompts in a row are two turns when the transcript tells them apart", async () => {
	const box = sandbox();
	try {
		const first = [
			{ type: "USER_INPUT", step_index: 0, content: "continue" },
			{ type: "PLANNER_RESPONSE", step_index: 1, content: "Done in #12." },
		];
		writeTranscript(box, first);
		const at = { cwd: box.noVault, lastUserInput: "continue" };
		assert.match((await hook(box, stop(box, at))).reason, /never links #12/);
		assert.deepEqual(await hook(box, stop(box, at)), { decision: "allow" });
		writeTranscript(box, [...first, { type: "USER_INPUT", step_index: 2, content: "continue" }, { type: "PLANNER_RESPONSE", step_index: 3, content: "Now #13." }]);
		assert.match((await hook(box, stop(box, at))).reason, /never links #13/, "the second prompt has its own fired rules");
		assert.equal(state(box).turnStep, "2");
		await hook(box, run(box, CREATE, { lastUserInput: "continue", transcriptPath: undefined }));
		assert.equal(state(box).prCreatedUnchecked, true, "an event without a transcript keeps the turn");
		assert.equal(state(box).turnStep, "2");
	} finally {
		box.cleanup();
	}
});

test("the vault watermark survives prompts, so a later trivial prompt doesn't re-classify the earlier exchange", async () => {
	const box = sandbox();
	try {
		const durable = [
			{ type: "USER_INPUT", step_index: 0, content: "Why does tea refuse the repo?" },
			{ type: "PLANNER_RESPONSE", step_index: 3, content: LONG_ANSWER },
		];
		writeTranscript(box, durable);
		const ts = mockTypeSafe();
		const env = { TYPESAFE_API_KEY: "k" };
		const first = await hook(box, stop(box, { lastUserInput: "Why does tea refuse the repo?" }), env, ts.fetchImpl);
		assert.equal(first.decision, "continue");
		assert.equal(ts.calls.length, 1);
		assert.equal(state(box).lastVaultEntryId, "3");
		writeTranscript(box, [...durable, { type: "USER_INPUT", step_index: 4, content: "thanks" }, { type: "PLANNER_RESPONSE", step_index: 5, content: "You're welcome." }]);
		assert.deepEqual(await hook(box, stop(box, { lastUserInput: "thanks" }), env, ts.fetchImpl), { decision: "allow" });
		assert.equal(ts.calls.length, 1, "the earlier exchange is behind the watermark");
	} finally {
		box.cleanup();
	}
	// Mid-discussion (not resting) keeps the watermark, so the proposal is classified with its confirmation.
	const box2 = sandbox();
	try {
		const proposal = [
			{ type: "USER_INPUT", step_index: 0, content: "Why does tea refuse the repo?" },
			{ type: "PLANNER_RESPONSE", step_index: 1, content: `${LONG_ANSWER} Shall I apply it?` },
		];
		writeTranscript(box2, proposal);
		const ts = mockTypeSafe((body) => ({ answers: answers(0.9, body.state.recent_turns.length > 2 ? 0.9 : 0.2, 0.9) }));
		const env = { TYPESAFE_API_KEY: "k" };
		assert.deepEqual(await hook(box2, stop(box2, { lastUserInput: "why" }), env, ts.fetchImpl), { decision: "allow" });
		assert.equal(state(box2).lastVaultEntryId, undefined);
		writeTranscript(box2, [...proposal, { type: "USER_INPUT", step_index: 2, content: "yes" }, { type: "PLANNER_RESPONSE", step_index: 3, content: LONG_ANSWER }]);
		assert.equal((await hook(box2, stop(box2, { lastUserInput: "yes" }), env, ts.fetchImpl)).decision, "continue");
		assert.equal(ts.calls[1].body.state.recent_turns.length, 4, "proposal and confirmation together");
		// A vault edit during a prompt advances the watermark too.
		writeTranscript(box2, [...proposal, { type: "USER_INPUT", step_index: 2, content: "yes" }, { type: "PLANNER_RESPONSE", step_index: 3, content: LONG_ANSWER }, { type: "USER_INPUT", step_index: 6, content: "capture" }, { type: "PLANNER_RESPONSE", step_index: 7, content: "Captured." }]);
		await hook(box2, post(box2, "edit_file", { Path: join(box2.vault, "INDEX.md") }, { lastUserInput: "capture" }));
		assert.deepEqual(await hook(box2, stop(box2, { lastUserInput: "capture" }), env, ts.fetchImpl), { decision: "allow" });
		assert.equal(state(box2).lastVaultEntryId, "7");
	} finally {
		box2.cleanup();
	}
});

test("stream rules fire from transcript.jsonl once per prompt and don't loop", async () => {
	const box = sandbox();
	try {
		writeTranscript(box, [
			{ type: "USER_INPUT", content: "status?" },
			{ type: "GENERIC", content: "tool output mentioning #99 and lane A" },
			{ type: "PLANNER_RESPONSE", content: "Done in #12; lane C next." },
		]);
		const r = await hook(box, stop(box, { cwd: box.noVault, workspacePaths: [box.noVault] }));
		assert.match(r.reason, /bare issue[\s\S]*labels of your own/);
		assert.match(r.reason, /Write the whole reply again/);
		assert.deepEqual(state(box).firedRules, ["bare-issue-reference", "coined-label"]);
		assert.deepEqual(await hook(box, stop(box, { cwd: box.noVault })), { decision: "allow" }, "a retry that still breaks them is kept");
		writeTranscript(box, [
			{ type: "USER_INPUT", content: "status?" },
			{ type: "PLANNER_RESPONSE", content: "Served at http://localhost:3000" },
		]);
		assert.match((await hook(box, stop(box, { cwd: box.noVault }))).reason, /tailscale serve/, "a rule not yet fired still fires");
		writeTranscript(box, [{ type: "USER_INPUT", content: "ok" }, { type: "PLANNER_RESPONSE", content: "Clean, see [#12](https://example.invalid/12) and `lane A`." }]);
		assert.deepEqual(await hook(box, stop(box, { cwd: box.noVault, lastUserInput: "ok" })), { decision: "allow" }, "links and code pass");
	} finally {
		box.cleanup();
	}
});

test("a truncated reply is read from transcript_full.jsonl", async () => {
	const box = sandbox();
	try {
		writeTranscript(box, [
			{ type: "USER_INPUT", content: "status?" },
			{ type: "PLANNER_RESPONSE", step_index: 4, content: "All done, the long part follows", truncated_fields: ["content"] },
		]);
		writeTranscript(
			box,
			[
				{ type: "USER_INPUT", content: "status?" },
				{ type: "PLANNER_RESPONSE", step_index: 4, content: `All done, the long part follows ${"x ".repeat(500)} and finally lane B picks it up.` },
			],
			join(dirname(box.transcript), "transcript_full.jsonl"),
		);
		assert.match(readTranscript(box.transcript).at(-1)!.text, /lane B/);
		const r = await hook(box, stop(box, { cwd: box.noVault }));
		assert.match(r.reason, /labels of your own/);
	} finally {
		box.cleanup();
	}
	const box2 = sandbox();
	try {
		writeTranscript(box2, [{ type: "PLANNER_RESPONSE", content: "Short reply, lane B.", truncated_fields: "content" }]);
		assert.match(readTranscript(box2.transcript).at(-1)!.text, /lane B/, "no transcript_full.jsonl keeps the truncated text");
	} finally {
		box2.cleanup();
	}
});

test("the vault check classifies a resting exchange through TypeSafe System One and asks once", async () => {
	const box = sandbox();
	try {
		restingExchange(box);
		const ts = mockTypeSafe();
		const r = await hook(box, stop(box), { TYPESAFE_API_KEY: "test-key", TYPESAFE_SYSTEM_ONE_URL: "https://typesafe.invalid/v1/systemone" }, ts.fetchImpl);
		assert.equal(r.decision, "continue");
		assert.match(r.reason, new RegExp(`${box.vault.replace(/[.*+?^${}()|[\]\\]/g, "\\$&")}`));
		assert.equal(ts.calls.length, 1);
		const call = ts.calls[0];
		assert.equal(call.url, "https://typesafe.invalid/v1/systemone");
		assert.equal(call.init.method, "POST");
		assert.equal(call.init.headers.Authorization, "Bearer test-key");
		assert.equal(call.init.headers["Content-Type"], "application/json");
		assert.equal(call.body.model, "jev-latest");
		assert.deepEqual(Object.keys(call.body).sort(), ["model", "questions", "state"]);
		for (const q of Object.values<any>(call.body.questions)) assert.equal(q.type, "noul", "bool goes on the wire as noul");
		assert.equal(call.body.state.workspace, "alpha-workspace");
		assert.deepEqual(call.body.state.recent_turns.map((t: any) => t.role), ["user", "assistant"]);
		assert.deepEqual(await hook(box, stop(box), { TYPESAFE_API_KEY: "test-key" }, ts.fetchImpl), { decision: "allow" });
		assert.equal(ts.calls.length, 1);
	} finally {
		box.cleanup();
	}
});

test("the vault check stays quiet on routine turns, when disabled, after a vault edit, outside a workspace and without a key", async () => {
	const box = sandbox();
	try {
		restingExchange(box);
		const routine = mockTypeSafe(() => ({ answers: answers(0.2, 0.9, 0.9) }));
		assert.deepEqual(await hook(box, stop(box), { TYPESAFE_API_KEY: "k" }, routine.fetchImpl), { decision: "allow" });
		assert.equal(routine.calls.length, 1);

		for (const env of [{ AGENT_VAULT_CAPTURE: "0" }, { PI_VAULT_CAPTURE: "0" }]) {
			assert.deepEqual(await hook(box, stop(box, { lastUserInput: JSON.stringify(env) }), { TYPESAFE_API_KEY: "k", ...env }), { decision: "allow" });
		}
		await hook(box, post(box, "edit_file", { Path: join(box.vault, "INDEX.md") }, { lastUserInput: "edited" }));
		assert.deepEqual(await hook(box, stop(box, { lastUserInput: "edited" }), { TYPESAFE_API_KEY: "k" }), { decision: "allow" }, "vaultTouched");
		assert.deepEqual(await hook(box, stop(box, { cwd: box.noVault, workspacePaths: [box.noVault], lastUserInput: "nv" }), { TYPESAFE_API_KEY: "k" }), { decision: "allow" });
		assert.deepEqual(await hook(box, stop(box, { lastUserInput: "nokey" }), {}), { decision: "allow" }, "no key in env or secrets file");
	} finally {
		box.cleanup();
	}
});

test("the vault check fails open on HTTP errors, malformed replies, network errors and timeouts", async () => {
	const failures: [string, typeof fetch][] = [
		["http 401", (async () => new Response("no", { status: 401 })) as typeof fetch],
		["http 500", (async () => new Response("no", { status: 500 })) as typeof fetch],
		["no answers", (async () => new Response("{}", { status: 200 })) as typeof fetch],
		["bad json", (async () => new Response("not json", { status: 200 })) as typeof fetch],
		["network", (async () => { throw new TypeError("fetch failed"); }) as typeof fetch],
		[
			"timeout",
			((_url: any, init: any) =>
				new Promise((_resolve, reject) => init.signal.addEventListener("abort", () => reject(init.signal.reason)))) as typeof fetch,
		],
	];
	for (const [label, impl] of failures) {
		const box = sandbox();
		try {
			restingExchange(box);
			const started = Date.now();
			assert.deepEqual(await hook(box, stop(box), { TYPESAFE_API_KEY: "k" }, impl, 50), { decision: "allow" }, label);
			assert.ok(Date.now() - started < 2_000, `${label} returned promptly`);
		} finally {
			box.cleanup();
		}
	}
});

test("the TypeSafe key comes from the environment or ~/.secrets/pi-durable/sgg.env", async () => {
	const box = sandbox();
	try {
		assert.equal(readTypeSafeApiKey({}, box.home), undefined);
		mkdirSync(join(box.home, ".secrets", "pi-durable"), { recursive: true });
		const file = join(box.home, ".secrets", "pi-durable", "sgg.env");
		for (const [line, want] of [
			["TYPESAFE_API_KEY=plain", "plain"],
			["export TYPESAFE_API_KEY=exported", "exported"],
			[`TYPESAFE_API_KEY="double quoted"`, "double quoted"],
			["export TYPESAFE_API_KEY='single'", "single"],
		]) {
			writeFileSync(file, `# comment\nOTHER=1\n${line}\n`);
			assert.equal(readTypeSafeApiKey({}, box.home), want, line);
		}
		assert.equal(readTypeSafeApiKey({ TYPESAFE_API_KEY: "from-env" }, box.home), "from-env");

		restingExchange(box);
		const ts = mockTypeSafe();
		assert.equal((await hook(box, stop(box), {}, ts.fetchImpl)).decision, "continue");
		assert.equal(ts.calls[0].init.headers.Authorization, "Bearer single");
	} finally {
		box.cleanup();
	}
});

test("classifyWithTypeSafe maps noul answers back to bool and keeps choice and score", async () => {
	const ts = mockTypeSafe(() => ({ answers: { a: { type: "noul", noul: 0.75 }, b: { type: "choice", choice: "x" } } }));
	const result = await classifyWithTypeSafe(
		{ s: 1 },
		{ a: { type: "bool", instructions: "?" }, b: { type: "choice", instructions: "?", choices: ["x", "y"] } },
		{ apiKey: "k", fetch: ts.fetchImpl, classifier: { provider: "typesafe", model: "jev-test" } },
	);
	assert.deepEqual(result, { status: "ok", answers: { a: { type: "bool", probability: 0.75 }, b: { type: "choice", choice: "x" } } });
	assert.equal(ts.calls[0].body.questions.a.type, "noul");
	assert.equal(ts.calls[0].body.questions.b.type, "choice");
	assert.equal(ts.calls[0].body.model, "jev-test");
	assert.equal(ts.calls[0].url, "https://api.typesafe.ai/v1/systemone");
	assert.deepEqual(await classifyWithTypeSafe({}, {}, { apiKey: "k", fetch: ts.fetchImpl, classifier: { provider: "other", model: "m" } }), { status: "unavailable" });
	assert.deepEqual(await classifyWithTypeSafe({}, {}, { env: {}, homeDir: "/nonexistent", fetch: ts.fetchImpl, classifier: { provider: "typesafe", model: "m" } }), { status: "unavailable" });
});

test("state lives in the artifact directory's scratch/ and a missing artifact directory fails open", async () => {
	const box = sandbox();
	try {
		await hook(box, run(box, CREATE));
		assert.ok(existsSync(statePath(box)));
		assert.deepEqual(await hook(box, run(box, CREATE, { artifactDirectoryPath: undefined })), {});
		assert.equal((await hook(box, stop(box, { artifactDirectoryPath: undefined, cwd: box.noVault }))).decision, "allow");
		writeFileSync(statePath(box), "{not json");
		assert.deepEqual(await hook(box, run(box, CREATE)), {}, "corrupt state starts over");
		assert.equal(state(box).prCreatedUnchecked, true);
	} finally {
		box.cleanup();
	}
});

test("unknown events and malformed input answer a no-op", async () => {
	const box = sandbox();
	try {
		assert.deepEqual(await handle({ hookEventName: "PreToolUse" }, { env: {} }), {});
		assert.deepEqual(await handle({}, { env: {} }), {});
		assert.deepEqual(await handle(null, { env: {} }), {});
	} finally {
		box.cleanup();
	}
});

test("the hook runs as a script: protojson in on stdin, protojson out on stdout", () => {
	const box = sandbox();
	try {
		const env = { PATH: process.env.PATH ?? "", HOME: box.home, TMPDIR: tmpdir(), LANG: "en_US.UTF-8" };
		const call = (input: any, extra: Record<string, string> = {}) => {
			const r = spawnSync(process.execPath, [hookFile], { input: JSON.stringify(input), env: { ...env, ...extra }, encoding: "utf8", timeout: 20_000 });
			assert.equal(r.status, 0, r.stderr);
			assert.equal(r.stderr.replace(/.*ExperimentalWarning.*\n?|.*--trace-warnings.*\n?/g, ""), "");
			return JSON.parse(r.stdout);
		};
		assert.deepEqual(call(run(box, CREATE)), {});
		const out = call(stop(box, { cwd: box.noVault }));
		assert.deepEqual(Object.keys(out).sort(), ["decision", "reason"]);
		assert.match(out.reason, /check_self_review\.py/);
		assert.deepEqual(call(stop(box, { cwd: box.noVault })), { decision: "allow" });
		assert.deepEqual(call(stop(box), { AGENT_HOOKS_DISABLE: "1" }), { decision: "allow" });
		const garbage = spawnSync(process.execPath, [hookFile], { input: "not json", env, encoding: "utf8", timeout: 20_000 });
		assert.deepEqual(JSON.parse(garbage.stdout), {});
	} finally {
		box.cleanup();
	}
});
