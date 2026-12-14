// Checks whether a TUI conversation in a workspace with a `vault/` settled durable
// project knowledge that was not yet written to the vault, and prompts the agent once
// to capture it before settling.
//
// Uses TypeSafe's Jev decision model (`typesafe/jev-latest`) through
// `ctx.modelRegistry.classify()` so routine turns cost zero chat-model tokens and
// stay silent. Only runs in interactive TUI sessions; set `PI_VAULT_CAPTURE=0` to
// disable. Never silently falls back to a chat model when Jev is unavailable.
import { existsSync, realpathSync, statSync } from "node:fs";
import { homedir } from "node:os";
import { basename, dirname, isAbsolute, join, relative, resolve } from "node:path";
import type { ExtensionAPI, ExtensionContext } from "@earendil-works/pi-coding-agent";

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
const DEFAULT_TIMEOUT_MS = 5_000;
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

function boolProbability(answers: any, key: string): number {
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

type ClassifyOutcome =
	| { status: "ok"; answers: any }
	| { status: "unavailable" }
	| { status: "error"; message?: string };

function combineSignals(parent: AbortSignal | undefined, timeoutMs: number): AbortSignal {
	const timeout = AbortSignal.timeout(timeoutMs);
	return parent ? AbortSignal.any([parent, timeout]) : timeout;
}

async function classifyTurns(
	ctx: ExtensionContext,
	vault: VaultInfo,
	turns: TurnExcerpt[],
	timeoutMs: number = DEFAULT_TIMEOUT_MS,
): Promise<ClassifyOutcome> {
	const registry = (ctx as any).modelRegistry;
	if (!registry || typeof registry.classify !== "function") return { status: "unavailable" };

	const signal = combineSignals((ctx as any).signal, timeoutMs);
	let jev: any;
	try {
		if (typeof registry.getAvailableOfType === "function") {
			const available = await registry.getAvailableOfType("classifier", "typesafe", { signal });
			jev = available?.find((m: any) => m?.provider === "typesafe" && m?.id === "jev-latest");
		} else if (typeof registry.findOfType === "function") {
			jev = registry.findOfType("classifier", "typesafe", "jev-latest");
		}
	} catch (error) {
		return { status: "error", message: error instanceof Error ? error.message : String(error) };
	}

	if (!jev) return { status: "unavailable" };

	try {
		const result = await registry.classify(
			jev,
			{
				state: {
					workspace: vault.workspaceName,
					vault_path: vault.realPath,
					recent_turns: turns,
				},
				questions: CLASSIFY_QUESTIONS,
			},
			{ signal },
		);
		if (result?.stopReason !== "stop") {
			return { status: "error", message: result?.errorMessage };
		}
		return { status: "ok", answers: result.answers };
	} catch (error) {
		return { status: "error", message: error instanceof Error ? error.message : String(error) };
	}
}

export interface VaultCaptureOptions {
	homeDir?: string;
	timeoutMs?: number;
	env?: NodeJS.ProcessEnv;
}

export default function (pi: ExtensionAPI, options: VaultCaptureOptions = {}) {
	const env = options.env ?? process.env;
	if (env.PI_VAULT_CAPTURE === "0") return;

	const homeDir = options.homeDir ?? homedir();
	const timeoutMs = options.timeoutMs ?? DEFAULT_TIMEOUT_MS;

	let vault: VaultInfo | undefined;
	let lastCheckedEntryId: string | undefined;
	let vaultTouchedSinceLastCheck = false;
	let nudgedThisRun = false;
	let inCaptureTurn = false;
	let warnedNoJev = false;

	const ensureVault = (ctx: ExtensionContext): VaultInfo | undefined => {
		if (!vault && ctx?.cwd) vault = findWorkspaceVault(ctx.cwd, homeDir);
		return vault;
	};

	const resetSession = (ctx: ExtensionContext) => {
		vault = ctx?.cwd ? findWorkspaceVault(ctx.cwd, homeDir) : undefined;
		lastCheckedEntryId = ctx?.sessionManager?.getLeafId?.() ?? undefined;
		vaultTouchedSinceLastCheck = false;
		nudgedThisRun = false;
		inCaptureTurn = false;
		warnedNoJev = false;
	};

	pi.on("session_start", async (_event, ctx) => {
		resetSession(ctx);
	});

	pi.on("before_agent_start", async (event) => {
		nudgedThisRun = false;
		const e = event as any;
		inCaptureTurn = e?.messageType === "custom" && e?.message?.customType === "vault-capture";
	});

	pi.on("tool_result", async (event, ctx) => {
		const e = event as any;
		if (e?.isError) return;
		const activeVault = ensureVault(ctx);
		if (!activeVault) return;
		if (touchesVault(String(e?.toolName ?? ""), e?.input, activeVault, ctx?.cwd ?? "")) {
			vaultTouchedSinceLastCheck = true;
		}
	});

	pi.on("agent_before_settle", async (event, ctx) => {
		if (ctx?.mode !== "tui") return;
		const activeVault = ensureVault(ctx);
		if (!activeVault) return;

		const leafId = ctx.sessionManager?.getLeafId?.() ?? undefined;
		if (inCaptureTurn) {
			lastCheckedEntryId = leafId ?? lastCheckedEntryId;
			vaultTouchedSinceLastCheck = false;
			inCaptureTurn = false;
			return;
		}
		if (nudgedThisRun) return;
		if (vaultTouchedSinceLastCheck) {
			lastCheckedEntryId = leafId ?? lastCheckedEntryId;
			vaultTouchedSinceLastCheck = false;
			return;
		}

		const branch = ctx.sessionManager?.getBranch?.() ?? [];
		const { turns, latestEntryId, assistantChars } = extractRecentTurns(branch, lastCheckedEntryId);
		if (turns.length < 2 || !turns.some((t) => t.role === "user") || assistantChars < MIN_ASSISTANT_CHARS) {
			return;
		}

		const outcome = await classifyTurns(ctx, activeVault, turns, timeoutMs);
		if (outcome.status === "unavailable") {
			if (!warnedNoJev && ctx.hasUI) {
				warnedNoJev = true;
				ctx.ui.notify("vault-capture: typesafe/jev-latest unavailable; skipping automatic vault checks", "warning");
			}
			return;
		}
		if (outcome.status !== "ok") return;

		if (shouldCapture(outcome.answers, { requireResting: true })) {
			nudgedThisRun = true;
			inCaptureTurn = true;
			lastCheckedEntryId = latestEntryId ?? lastCheckedEntryId;
			return {
				entries: [
					...event.entries,
					{
						type: "custom_message",
						customType: "vault-capture",
						content: captureInstruction(activeVault),
						display: false,
					},
				],
				continue: true,
			};
		}

		// Advance watermark on completed routine turns; preserve it mid-discussion so
		// the next turn's confirmation is classified alongside the proposal.
		if (boolProbability(outcome.answers, "resting_point") >= THRESHOLDS.resting) {
			lastCheckedEntryId = latestEntryId ?? lastCheckedEntryId;
		}
	});

	pi.on("session_before_switch", async (event, ctx) => {
		if (ctx?.mode !== "tui" || !ctx.hasUI) return;
		if (event.reason !== "new" && event.reason !== "resume") return;
		const activeVault = ensureVault(ctx);
		if (!activeVault || vaultTouchedSinceLastCheck || inCaptureTurn) return;

		const branch = ctx.sessionManager?.getBranch?.() ?? [];
		const { turns, latestEntryId, assistantChars } = extractRecentTurns(branch, lastCheckedEntryId);
		if (turns.length < 2 || !turns.some((t) => t.role === "user") || assistantChars < MIN_ASSISTANT_CHARS) {
			return;
		}

		const outcome = await classifyTurns(ctx, activeVault, turns, timeoutMs);
		if (outcome.status !== "ok" || !shouldCapture(outcome.answers, { requireResting: false })) {
			return;
		}

		const captureFirst = await ctx.ui.confirm(
			"Update workspace vault before switching?",
			`Recent turns look worth capturing in ${activeVault.realPath}. Stay in this session and capture them first?`,
		);
		if (!captureFirst) return;

		lastCheckedEntryId = latestEntryId ?? lastCheckedEntryId;
		inCaptureTurn = true;
		queueMicrotask(() => {
			pi.sendMessage(
				{
					customType: "vault-capture",
					content: captureInstruction(activeVault),
					display: false,
				},
				{ triggerTurn: true },
			);
		});
		return { cancel: true };
	});
}
