#!/usr/bin/env node
// The Antigravity CLI's guardrails: the same four checks Pi's extensions run (background-agent-watch,
// self-review-gate, stream-rules, vault-capture), as one hook for the `PostToolUse` and `Stop` events.
//
// Reads one camelCase protojson event on stdin and writes one on stdout. `PostToolUse` records what a
// successful tool call did and always answers `{}`. `Stop` answers `{"decision": "allow"}` or one
// `{"decision": "continue", "reason": ...}`. The fast checks are gathered together, in this order, so
// a stop that owes more than one never drops any:
//   1. a background agent was started or prompted and no watch is running (only when `fullyIdle`: a
//      background run_command such as rex_wait.sh still running is the watch);
//   2. a pull request was created without a passing check_self_review.py;
//   3. the last reply broke a stream rule (Antigravity can't withdraw a reply, so it asks for a
//      corrected one).
// Only when none of them fires, the vault check runs: a resting point in a workspace with a `vault/`
// that TypeSafe's classifier says settled durable knowledge not yet captured. It classifies only
// transcript turns after a watermark kept across prompts, which advances on a vault edit, a nudge or
// a resting turn (Pi's vault-capture rule), so a later "thanks" never re-sends the earlier exchange.
// Each check fires at most once per user prompt (keyed by `lastUserInput` and the prompt's
// transcript `step_index`), and a stop inside a continuation (`continuationActive`) is always
// allowed, so nothing loops. State is kept per conversation in
// `<artifactDirectoryPath>/scratch/.guardrails-state.json`. Every failure fails open.
//
// `AGENT_HOOKS_DISABLE=1` turns it off (headless cold reviewers set it); `AGENT_VAULT_CAPTURE=0` or
// `PI_VAULT_CAPTURE=0` turns off the vault check alone.
import { existsSync, mkdirSync, readFileSync, realpathSync, renameSync, writeFileSync } from "node:fs";
import { homedir } from "node:os";
import { dirname, join } from "node:path";
import { fileURLToPath } from "node:url";
import { backgroundCommandWatchNudge, configuredReviewers, runsWait, startsOrPromptsBackgroundAgent } from "../lib/background-watch-core.ts";
import { GATE_REMINDER, recordCommand } from "../lib/self-review-core.ts";
import { broken, linksOnlyInstruction, retryInstruction } from "../lib/stream-rules-core.ts";
import {
	boolProbability,
	captureInstruction,
	classifyWithTypeSafe,
	CLASSIFY_QUESTIONS,
	extractRecentTurns,
	findWorkspaceVault,
	MIN_ASSISTANT_CHARS,
	readTypeSafeApiKey,
	shouldCapture,
	THRESHOLDS,
	touchesVault,
} from "../lib/vault-capture-core.ts";

type Env = Record<string, string | undefined>;

export interface GuardrailsState {
	/** The user prompt (`lastUserInput`) the per-turn fields below belong to. */
	turnKey: string;
	/** That prompt's transcript step, when known, so two identical prompts are two turns. */
	turnStep?: string;
	/** A current check_self_review.py pass (kept across prompts, made stale by a commit). */
	selfReviewPassed: boolean;
	/** The last transcript turn the vault check has accounted for (kept across prompts). */
	lastVaultEntryId?: string;
	prCreatedUnchecked: boolean;
	backgroundAgentUnwatched: boolean;
	vaultTouched: boolean;
	nudgedBackgroundWatch: boolean;
	nudgedSelfReview: boolean;
	firedRules: string[];
	vaultClassified: boolean;
}

export type HookOutput = Record<string, never> | { decision: "allow" } | { decision: "continue"; reason: string };

export interface HookOptions {
	env?: Env;
	homeDir?: string;
	fetch?: typeof fetch;
	/** TypeSafe call timeout; 5000 ms by default. */
	timeoutMs?: number;
}

const STATE_FILE = join("scratch", ".guardrails-state.json");
const ALLOW = { decision: "allow" } as const;
const FILE_TOOLS: Record<string, "write" | "edit"> = { write_file: "write", edit_file: "edit" };

function freshState(turnKey = "", turnStep?: string): GuardrailsState {
	return {
		turnKey,
		turnStep,
		selfReviewPassed: false,
		prCreatedUnchecked: false,
		backgroundAgentUnwatched: false,
		vaultTouched: false,
		nudgedBackgroundWatch: false,
		nudgedSelfReview: false,
		firedRules: [],
		vaultClassified: false,
	};
}

/**
 * The state for this event's prompt. A different `lastUserInput`, or the same text at a different
 * transcript step, starts the per-prompt fields over. An event that can't read the step (no
 * transcript yet) matches on the text alone, and the first event that can read it records it.
 */
function forTurn(state: GuardrailsState, turnKey: string, turnStep: string | undefined): GuardrailsState {
	const sameStep = state.turnStep === undefined || turnStep === undefined || state.turnStep === turnStep;
	if (state.turnKey === turnKey && sameStep) return { ...state, turnStep: state.turnStep ?? turnStep };
	return { ...freshState(turnKey, turnStep), selfReviewPassed: state.selfReviewPassed, lastVaultEntryId: state.lastVaultEntryId };
}

function statePath(input: any): string | undefined {
	const dir = input?.artifactDirectoryPath;
	return typeof dir === "string" && dir ? join(dir, STATE_FILE) : undefined;
}

export function loadState(path: string | undefined): GuardrailsState {
	if (!path) return freshState();
	try {
		const parsed = JSON.parse(readFileSync(path, "utf8"));
		return { ...freshState(), ...parsed, firedRules: Array.isArray(parsed?.firedRules) ? parsed.firedRules : [] };
	} catch {
		return freshState();
	}
}

function saveState(path: string | undefined, state: GuardrailsState): void {
	if (!path) return;
	try {
		mkdirSync(dirname(path), { recursive: true });
		const tmp = `${path}.${process.pid}.${Date.now()}.tmp`;
		writeFileSync(tmp, `${JSON.stringify(state, null, 2)}\n`);
		renameSync(tmp, path);
	} catch {
		// fail open: a lost state write costs at most one missed or repeated reminder
	}
}

function cwdOf(input: any): string {
	if (typeof input?.cwd === "string" && input.cwd) return input.cwd;
	const first = Array.isArray(input?.workspacePaths) ? input.workspacePaths[0] : undefined;
	return typeof first === "string" ? first : "";
}

function onPostToolUse(input: any, state: GuardrailsState, homeDir: string, env: Env): GuardrailsState {
	if (typeof input?.error === "string" && input.error !== "") return state; // only successful calls count
	const name = String(input?.toolCall?.name ?? "");
	const args = input?.toolCall?.args ?? {};
	const cwd = cwdOf(input);
	let next = { ...state };
	if (name === "run_command") {
		const command = String(args.CommandLine ?? "");
		if (!command) return state;
		const review = recordCommand({ passed: next.selfReviewPassed, createdUnchecked: next.prCreatedUnchecked }, command, true);
		next.selfReviewPassed = review.passed;
		next.prCreatedUnchecked = review.createdUnchecked;
		// Reviewer surfaces come from this hook's env (AGENT_CONFIG_PATH), read only for a runner call.
		const reviewers = /dual_review_runner\.py/.test(command) ? configuredReviewers(env) : {};
		if (startsOrPromptsBackgroundAgent(command, reviewers)) next.backgroundAgentUnwatched = true;
		if (runsWait(command)) next.backgroundAgentUnwatched = false;
		const vault = cwd ? findWorkspaceVault(cwd, homeDir) : undefined;
		if (vault && touchesVault("bash", { command }, vault, cwd)) next.vaultTouched = true;
	} else if (FILE_TOOLS[name]) {
		const path = String(args.Path ?? "");
		const vault = cwd ? findWorkspaceVault(cwd, homeDir) : undefined;
		if (path && vault && touchesVault(FILE_TOOLS[name], { path }, vault, cwd)) next.vaultTouched = true;
	}
	return next;
}

export interface TranscriptTurn {
	/** The step's `step_index`, or its line position when it has none. */
	id: string;
	role: "user" | "assistant";
	text: string;
}

function readJsonl(path: string): any[] {
	let text: string;
	try {
		text = readFileSync(path, "utf8");
	} catch {
		return [];
	}
	const out: any[] = [];
	for (const line of text.split("\n")) {
		if (!line.trim()) continue;
		try {
			out.push(JSON.parse(line));
		} catch {
			// a partly written last line is skipped
		}
	}
	return out;
}

function truncatedContent(step: any): boolean {
	const t = step?.truncated_fields;
	if (Array.isArray(t)) return t.some((f) => String(f).includes("content"));
	return typeof t === "string" && t.includes("content");
}

/** A step's identity: Antigravity's `step_index`, or its position in the file. */
function stepId(step: any, position: number): string {
	return step?.step_index !== undefined ? String(step.step_index) : `#${position}`;
}

/** The full content of a truncated PLANNER_RESPONSE from the sibling transcript_full.jsonl. */
function fullContent(transcriptPath: string, step: any, fullCache: { rows?: any[] }): string | undefined {
	const fullPath = join(dirname(transcriptPath), "transcript_full.jsonl");
	if (!existsSync(fullPath)) return undefined;
	fullCache.rows ??= readJsonl(fullPath).filter((r) => r?.type === "PLANNER_RESPONSE");
	const match =
		step?.step_index !== undefined ? fullCache.rows.findLast((r) => r?.step_index === step.step_index) : fullCache.rows.at(-1);
	return typeof match?.content === "string" ? match.content : undefined;
}

/**
 * The conversation's user prompts and assistant replies from transcript.jsonl, in order. A reply whose
 * content was truncated is read from transcript_full.jsonl when that file exists.
 */
export function readTranscript(transcriptPath: string | undefined): TranscriptTurn[] {
	if (!transcriptPath) return [];
	const fullCache: { rows?: any[] } = {};
	const turns: TranscriptTurn[] = [];
	readJsonl(transcriptPath).forEach((step, position) => {
		const id = stepId(step, position);
		if (step?.type === "USER_INPUT" && typeof step.content === "string" && step.content.trim()) {
			turns.push({ id, role: "user", text: step.content });
		} else if (step?.type === "PLANNER_RESPONSE") {
			let text = typeof step.content === "string" ? step.content : "";
			if (truncatedContent(step)) text = fullContent(transcriptPath, step, fullCache) ?? text;
			if (text.trim()) turns.push({ id, role: "assistant", text });
		}
	});
	return turns;
}

/** The step of the transcript's latest user prompt, or undefined without a readable transcript. */
function lastUserStep(transcriptPath: string | undefined): string | undefined {
	if (!transcriptPath) return undefined;
	let found: string | undefined;
	readJsonl(transcriptPath).forEach((step, position) => {
		if (step?.type === "USER_INPUT") found = stepId(step, position);
	});
	return found;
}

function lastReply(turns: TranscriptTurn[]): string {
	const last = turns.at(-1);
	return last?.role === "assistant" ? last.text : "";
}

const cont = (reason: string): HookOutput => ({ decision: "continue", reason });

/** Background watch, self-review and stream rules: every one owed now, marked as delivered. */
function fastGuardrails(input: any, next: GuardrailsState, turns: TranscriptTurn[]): string[] {
	const reasons: string[] = [];
	if (input?.fullyIdle === true && next.backgroundAgentUnwatched && !next.nudgedBackgroundWatch) {
		next.nudgedBackgroundWatch = true;
		reasons.push(backgroundCommandWatchNudge());
	}
	if (next.prCreatedUnchecked && !next.nudgedSelfReview) {
		next.nudgedSelfReview = true;
		reasons.push(GATE_REMINDER);
	}
	const reply = lastReply(turns);
	const hit = broken(reply, new Set(next.firedRules));
	if (hit.length > 0) {
		next.firedRules = [...next.firedRules, ...hit.map((r) => r.id)];
		reasons.push(linksOnlyInstruction(hit, reply) ?? retryInstruction(hit, false));
	}
	return reasons;
}

async function onStop(
	input: any,
	state: GuardrailsState,
	turns: TranscriptTurn[],
	options: Required<Pick<HookOptions, "env" | "homeDir">> & HookOptions,
): Promise<[HookOutput, GuardrailsState]> {
	const next = { ...state };
	const latest = turns.at(-1)?.id;
	// A vault edit, or the end of the capture continuation, accounts for everything said so far.
	if (next.vaultTouched) next.lastVaultEntryId = latest ?? next.lastVaultEntryId;
	if (input?.terminationReason !== "NO_TOOL_CALL" || input?.continuationActive === true) {
		if (input?.continuationActive === true && next.vaultClassified) next.lastVaultEntryId = latest ?? next.lastVaultEntryId;
		return [ALLOW, next];
	}

	const reasons = fastGuardrails(input, next, turns);
	if (reasons.length > 0) return [cont(reasons.join("\n\n")), next];

	const { env, homeDir } = options;
	if (env.AGENT_VAULT_CAPTURE === "0" || env.PI_VAULT_CAPTURE === "0" || next.vaultTouched || next.vaultClassified) return [ALLOW, next];
	const cwd = cwdOf(input);
	const vault = cwd ? findWorkspaceVault(cwd, homeDir) : undefined;
	if (!vault || !readTypeSafeApiKey(env, homeDir)) return [ALLOW, next];
	const entries = turns.map((t) => ({ id: t.id, type: "message", message: { role: t.role, content: t.text } }));
	const recent = extractRecentTurns(entries, next.lastVaultEntryId);
	if (recent.turns.length < 2 || !recent.turns.some((t) => t.role === "user") || recent.assistantChars < MIN_ASSISTANT_CHARS) {
		return [ALLOW, next];
	}
	next.vaultClassified = true;
	const result = await classifyWithTypeSafe(
		{ workspace: vault.workspaceName, vault_path: vault.realPath, recent_turns: recent.turns },
		CLASSIFY_QUESTIONS,
		{ env, homeDir, fetch: options.fetch, timeoutMs: options.timeoutMs },
	);
	if (result.status !== "ok") return [ALLOW, next];
	// Advance on a resting turn, durable or routine; keep the watermark mid-discussion so a proposal
	// and its confirmation are classified together (Pi's vault-capture rule).
	if (boolProbability(result.answers, "resting_point") >= THRESHOLDS.resting) {
		next.lastVaultEntryId = recent.latestEntryId ?? next.lastVaultEntryId;
	}
	if (shouldCapture(result.answers, { requireResting: true })) return [cont(captureInstruction(vault)), next];
	return [ALLOW, next];
}

function defaultOutput(input: any): HookOutput {
	return input?.hookEventName === "Stop" ? ALLOW : {};
}

/** Handle one hook event. Never throws: any failure answers the event's no-op. */
export async function handle(input: any, options: HookOptions = {}): Promise<HookOutput> {
	const env = options.env ?? process.env;
	const homeDir = options.homeDir ?? (env.HOME || homedir());
	try {
		if (env.AGENT_HOOKS_DISABLE === "1") return defaultOutput(input);
		const event = input?.hookEventName;
		if (event !== "PostToolUse" && event !== "Stop") return {};
		const path = statePath(input);
		const transcriptPath = typeof input?.transcriptPath === "string" ? input.transcriptPath : undefined;
		const turnKey = typeof input?.lastUserInput === "string" ? input.lastUserInput : "";
		const state = forTurn(loadState(path), turnKey, lastUserStep(transcriptPath));
		if (event === "PostToolUse") {
			saveState(path, onPostToolUse(input, state, homeDir, env));
			return {};
		}
		const [output, next] = await onStop(input, state, readTranscript(transcriptPath), { ...options, env, homeDir });
		saveState(path, next);
		return output;
	} catch {
		return defaultOutput(input);
	}
}

async function readStdin(): Promise<string> {
	const chunks: Buffer[] = [];
	for await (const chunk of process.stdin) chunks.push(chunk as Buffer);
	return Buffer.concat(chunks).toString("utf8");
}

async function main(): Promise<void> {
	let input: any = {};
	try {
		input = JSON.parse((await readStdin()) || "{}");
	} catch {
		input = {};
	}
	const output = await handle(input);
	process.stdout.write(`${JSON.stringify(output)}\n`);
}

const invokedDirectly = !!process.argv[1] && realpathSync(process.argv[1]) === realpathSync(fileURLToPath(import.meta.url));
if (invokedDirectly) await main();
