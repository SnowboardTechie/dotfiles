// Workspace vault capture shared by every harness: finding the workspace `vault/`, noticing a tool call
// that wrote to it, the questions put to TypeSafe's Jev classifier and the thresholds its answers must
// clear, and the instruction that asks the agent to capture what settled. `classifyWithTypeSafe` calls
// TypeSafe's System One HTTP API directly for harnesses without Pi's model registry; it fails open.
//
// Used by dot-pi/agent/extensions/vault-capture.ts (Pi) and dot-agents/hooks/agy-guardrails-hook.ts
// (Antigravity CLI).
import { existsSync, readFileSync, realpathSync, statSync } from "node:fs";
import { homedir } from "node:os";
import { basename, dirname, isAbsolute, join, relative, resolve } from "node:path";
import { getClassifier, type ClassifierConfig } from "./agent-config.ts";

export interface VaultInfo {
	/** Logical `vault/` path discovered from `cwd` (may be a symlink). */
	path: string;
	/** Resolved real path to the vault directory. */
	realPath: string;
	/** Workspace directory name owning the resolved vault. */
	workspaceName: string;
}

export interface TurnExcerpt {
	role: "user" | "assistant";
	text: string;
}

export interface ExtractedTurns {
	turns: TurnExcerpt[];
	latestEntryId?: string;
	assistantChars: number;
}

export const THRESHOLDS = {
	durable: 0.65,
	resting: 0.65,
	adopted: 0.5,
} as const;

export const MIN_ASSISTANT_CHARS = 200;
export const DEFAULT_TIMEOUT_MS = 5_000;
const MAX_TURNS = 8;
const MAX_CHARS = 12_000;

export const CLASSIFY_QUESTIONS = {
	durable_knowledge: {
		type: "bool",
		instructions:
			"Did durable, reusable project knowledge settle in recent_turns that future agent sessions in this workspace should not have to rediscover?",
		criteria: {
			true: "A confirmed architectural/design decision, non-obvious root cause, operational constraint, environment gotcha, or reusable domain answer was established and is not trivially obvious from a small code diff or git log.",
			false: "Routine code edits, typo fixes, git/PR mechanics, status checks, greetings, brief lookups, or already-documented facts.",
		},
	},
	resting_point: {
		type: "bool",
		instructions:
			"Did the exchange reach a natural resting point where updating the vault now will not interrupt an unfinished back-and-forth?",
		criteria: {
			true: "The assistant delivered a complete answer, concluded an investigation, or finished an approved task without waiting on an immediate user choice or clarification.",
			false: "The assistant asked the user a question, presented options for the user to choose between, asked for approval, or is mid-debugging.",
		},
	},
	adopted_or_verified: {
		type: "bool",
		instructions:
			"Is the settled knowledge either empirically verified against code/tools/docs or explicitly approved/decided by the user?",
		criteria: {
			true: "Backed by verified observations from checking the codebase, tools, or docs, or explicitly confirmed/approved by the user.",
			false: "Speculative hypotheses, unverified guesses, or assistant-proposed ideas that the user has not yet adopted.",
		},
	},
} as const;

function safeRealpath(target: string): string {
	try {
		return realpathSync(target);
	} catch {
		return resolve(target);
	}
}

function isDirectory(target: string): boolean {
	try {
		return statSync(target).isDirectory();
	} catch {
		return false;
	}
}

function isInsideDir(target: string, dir: string): boolean {
	const rel = relative(dir, target);
	return rel === "" || (!rel.startsWith("..") && !isAbsolute(rel));
}

function resolveThroughExistingAncestor(target: string): string {
	let cur = resolve(target);
	const tail: string[] = [];
	while (!existsSync(cur)) {
		const parent = dirname(cur);
		if (parent === cur) return resolve(target);
		tail.unshift(basename(cur));
		cur = parent;
	}
	return join(safeRealpath(cur), ...tail);
}

/**
 * Walk upward from `cwd` (stopping before `homeDir` and filesystem root) to find
 * a workspace `vault/` directory. Follows symlinks such as `repos/dotfiles/vault -> ../../vault`.
 */
export function findWorkspaceVault(cwd: string, homeDir: string = homedir()): VaultInfo | undefined {
	if (!cwd) return undefined;
	const homeLogical = resolve(homeDir);
	const homeReal = safeRealpath(homeLogical);
	let dir = resolve(cwd);

	while (true) {
		if (dir === homeLogical || safeRealpath(dir) === homeReal) return undefined;

		if (basename(dir) === "vault" && isDirectory(dir)) {
			const realPath = safeRealpath(dir);
			return { path: dir, realPath, workspaceName: basename(dirname(realPath)) };
		}

		const candidate = join(dir, "vault");
		if (isDirectory(candidate)) {
			const realPath = safeRealpath(candidate);
			return { path: candidate, realPath, workspaceName: basename(dirname(realPath)) };
		}

		const parent = dirname(dir);
		if (parent === dir) return undefined;
		dir = parent;
	}
}

const BASH_WRITE_OR_COMMIT = /\b(?:git\s+(?:-\S+\s+(?:\S+\s+)?)*(?:add|commit)|tee|mv|cp|rm|mkdir|touch)\b|>>?/;

/** True when a successful tool call wrote to or committed inside the workspace vault. */
export function touchesVault(toolName: string, input: any, vault: VaultInfo, cwd: string): boolean {
	if (toolName === "edit" || toolName === "write") {
		const rawPath = String(input?.path ?? "").trim();
		if (!rawPath) return false;
		const abs = isAbsolute(rawPath) ? resolve(rawPath) : resolve(cwd, rawPath);
		if (isInsideDir(abs, vault.path) || isInsideDir(abs, vault.realPath)) return true;
		const resolved = resolveThroughExistingAncestor(abs);
		return isInsideDir(resolved, vault.realPath);
	}
	if (toolName === "bash") {
		const cmd = String(input?.command ?? "");
		if (!cmd || !BASH_WRITE_OR_COMMIT.test(cmd)) return false;
		return cmd.includes(vault.realPath) || cmd.includes(vault.path) || /(?:^|[\s"'/])vault(?:\/|\b)/.test(cmd);
	}
	return false;
}

function messageText(message: any): string {
	const c = message?.content;
	if (typeof c === "string") return c.trim();
	if (!Array.isArray(c)) return "";
	return c
		.filter((block: any) => block?.type === "text" && typeof block.text === "string")
		.map((block: any) => block.text)
		.join("\n")
		.trim();
}

/** Extract bounded plain-text user/assistant turns from the active branch after `sinceEntryId`. */
export function extractRecentTurns(
	entries: readonly any[],
	sinceEntryId?: string,
	maxTurns: number = MAX_TURNS,
	maxChars: number = MAX_CHARS,
): ExtractedTurns {
	const latestEntryId = entries.length > 0 ? entries[entries.length - 1]?.id : undefined;
	let slice = entries;
	if (sinceEntryId) {
		const idx = entries.findIndex((e) => e?.id === sinceEntryId);
		if (idx >= 0) slice = entries.slice(idx + 1);
	}

	const collected: TurnExcerpt[] = [];
	for (const entry of slice) {
		if (entry?.type !== "message") continue;
		const role = entry.message?.role;
		if (role !== "user" && role !== "assistant") continue;
		const text = messageText(entry.message);
		if (!text) continue;
		collected.push({ role, text });
	}

	const window = collected.slice(-maxTurns);
	const perTurnCap = Math.max(400, Math.floor(maxChars / Math.max(1, window.length)));
	let remaining = maxChars;
	const turns: TurnExcerpt[] = [];
	for (const item of window) {
		if (remaining <= 0) break;
		const limit = Math.min(perTurnCap, remaining);
		const text = item.text.length > limit ? `${item.text.slice(0, Math.max(1, limit - 1))}…` : item.text;
		turns.push({ role: item.role, text });
		remaining -= text.length;
	}

	const assistantChars = turns
		.filter((t) => t.role === "assistant")
		.reduce((sum, t) => sum + t.text.length, 0);

	return { turns, latestEntryId, assistantChars };
}

export function boolProbability(answers: any, key: string): number {
	const answer = answers?.[key];
	return answer?.type === "bool" && typeof answer.probability === "number" ? answer.probability : 0;
}

export function shouldCapture(answers: any, options?: { requireResting?: boolean }): boolean {
	const durable = boolProbability(answers, "durable_knowledge");
	const adopted = boolProbability(answers, "adopted_or_verified");
	if (durable < THRESHOLDS.durable || adopted < THRESHOLDS.adopted) return false;
	if (options?.requireResting !== false) {
		const resting = boolProbability(answers, "resting_point");
		if (resting < THRESHOLDS.resting) return false;
	}
	return true;
}

export function captureInstruction(vault: VaultInfo): string {
	return (
		`Before settling, check whether durable project knowledge settled in the recent turns that belongs in ${vault.realPath} (workspace vault only — never ~/second-brain/). ` +
		`If verified findings, operational gotchas, or user-adopted decisions are not already captured there and are not trivially derivable from code or git log, load the vault-pkm skill and any ${vault.realPath}/AGENTS.md and ${vault.realPath}/INDEX.md, search first and extend existing notes before creating a new atomic spoke, reconcile INDEX.md/status.md if needed, commit the vault-only change directly to main in the vault's primary checkout and push, and briefly link the updated note(s) in your reply. ` +
		`If everything is already captured, derivable from code/git, or still tentative/unadopted, make no vault edit and do not mention this check.`
	);
}

export const TYPESAFE_SYSTEM_ONE_URL = "https://api.typesafe.ai/v1/systemone";
const SECRETS_FILE = join(".secrets", "pi-durable", "sgg.env");

type Env = Record<string, string | undefined>;

/** TYPESAFE_API_KEY from the environment, else from ~/.secrets/pi-durable/sgg.env; undefined if neither has it. */
export function readTypeSafeApiKey(env: Env = process.env, homeDir: string = env.HOME || homedir()): string | undefined {
	if (env.TYPESAFE_API_KEY) return env.TYPESAFE_API_KEY;
	let text: string;
	try {
		text = readFileSync(join(homeDir, SECRETS_FILE), "utf8");
	} catch {
		return undefined;
	}
	for (const line of text.split(/\r?\n/)) {
		const m = /^\s*(?:export\s+)?TYPESAFE_API_KEY\s*=\s*(.*?)\s*$/.exec(line);
		if (!m) continue;
		let value = m[1];
		const quoted = /^(["'])(.*)\1$/.exec(value);
		if (quoted) value = quoted[2];
		else value = value.replace(/\s+#.*$/, "");
		if (value) return value;
	}
	return undefined;
}

export type ClassifyResult = { status: "ok"; answers: Record<string, any> } | { status: "unavailable" } | { status: "error"; message: string };

export interface TypeSafeOptions {
	env?: Env;
	homeDir?: string;
	/** Defaults to TYPESAFE_SYSTEM_ONE_URL, or TYPESAFE_SYSTEM_ONE_URL in env. */
	url?: string;
	apiKey?: string;
	/** Defaults to the classifier in dot-agents/agent-config.json. */
	classifier?: ClassifierConfig;
	timeoutMs?: number;
	fetch?: typeof fetch;
	signal?: AbortSignal;
}

function toWire(questions: Record<string, any>): Record<string, any> {
	const wire: Record<string, any> = {};
	for (const [id, q] of Object.entries(questions)) wire[id] = q?.type === "bool" ? { ...q, type: "noul" } : q;
	return wire;
}

function fromWire(answers: Record<string, any>): Record<string, any> {
	const out: Record<string, any> = {};
	for (const [id, a] of Object.entries(answers ?? {})) {
		out[id] = a?.type === "noul" ? { type: "bool", probability: typeof a.noul === "number" ? a.noul : 0 } : a;
	}
	return out;
}

/**
 * Ask TypeSafe's System One API (`POST /v1/systemone`) the given questions about `state`. Public `bool`
 * questions go on the wire as `noul` and come back as `{ type: "bool", probability }`. Never throws:
 * no key or a non-TypeSafe classifier is `unavailable`; network, auth, timeout and malformed replies
 * are `error`.
 */
export async function classifyWithTypeSafe(
	state: unknown,
	questions: Record<string, any> = CLASSIFY_QUESTIONS,
	options: TypeSafeOptions = {},
): Promise<ClassifyResult> {
	const env = options.env ?? process.env;
	let classifier: ClassifierConfig;
	try {
		classifier = options.classifier ?? getClassifier(undefined, env);
	} catch (error) {
		return { status: "error", message: error instanceof Error ? error.message : String(error) };
	}
	if (classifier.provider !== "typesafe") return { status: "unavailable" };
	const apiKey = options.apiKey ?? readTypeSafeApiKey(env, options.homeDir ?? (env.HOME || homedir()));
	if (!apiKey) return { status: "unavailable" };
	const url = options.url ?? env.TYPESAFE_SYSTEM_ONE_URL ?? TYPESAFE_SYSTEM_ONE_URL;
	const doFetch = options.fetch ?? globalThis.fetch;
	const timeout = AbortSignal.timeout(options.timeoutMs ?? DEFAULT_TIMEOUT_MS);
	const signal = options.signal ? AbortSignal.any([options.signal, timeout]) : timeout;
	try {
		const response = await doFetch(url, {
			method: "POST",
			headers: { Authorization: `Bearer ${apiKey}`, "Content-Type": "application/json" },
			body: JSON.stringify({ model: classifier.model, state, questions: toWire(questions) }),
			signal,
		});
		if (!response.ok) return { status: "error", message: `TypeSafe System One returned HTTP ${response.status}` };
		const body: any = await response.json();
		if (!body || typeof body.answers !== "object" || body.answers === null) {
			return { status: "error", message: "TypeSafe System One reply has no answers" };
		}
		return { status: "ok", answers: fromWire(body.answers) };
	} catch (error) {
		return { status: "error", message: error instanceof Error ? error.message : String(error) };
	}
}
