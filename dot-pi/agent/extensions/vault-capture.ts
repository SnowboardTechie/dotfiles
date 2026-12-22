// Checks whether a TUI conversation in a workspace with a `vault/` settled durable
// project knowledge that was not yet written to the vault, and prompts the agent once
// to capture it before settling.
//
// Uses the classifier named in dot-agents/agent-config.json (TypeSafe's Jev decision model,
// `typesafe/jev-latest`) through `ctx.modelRegistry.classify()` so routine turns cost zero chat-model
// tokens and stay silent. Only runs in interactive TUI sessions; set `PI_VAULT_CAPTURE=0` to disable
// (`AGENT_HOOKS_DISABLE=1`, which cold reviewers run with, does too). Never silently falls back to a
// chat model when Jev is unavailable. The vault discovery, questions and thresholds live in
// dot-agents/lib/vault-capture-core.ts, shared with the Antigravity CLI hook.
import { homedir } from "node:os";
import type { ExtensionAPI, ExtensionContext } from "@earendil-works/pi-coding-agent";
import { getClassifier } from "../../../dot-agents/lib/agent-config.ts";
import {
	boolProbability,
	captureInstruction,
	CLASSIFY_QUESTIONS,
	DEFAULT_TIMEOUT_MS,
	extractRecentTurns,
	findWorkspaceVault,
	MIN_ASSISTANT_CHARS,
	shouldCapture,
	THRESHOLDS,
	touchesVault,
	type TurnExcerpt,
	type VaultInfo,
} from "../../../dot-agents/lib/vault-capture-core.ts";

export {
	captureInstruction,
	CLASSIFY_QUESTIONS,
	extractRecentTurns,
	findWorkspaceVault,
	MIN_ASSISTANT_CHARS,
	shouldCapture,
	THRESHOLDS,
	touchesVault,
	type ExtractedTurns,
	type TurnExcerpt,
	type VaultInfo,
} from "../../../dot-agents/lib/vault-capture-core.ts";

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
	classifier: { provider: string; model: string },
	timeoutMs: number = DEFAULT_TIMEOUT_MS,
): Promise<ClassifyOutcome> {
	const registry = (ctx as any).modelRegistry;
	if (!registry || typeof registry.classify !== "function") return { status: "unavailable" };

	const signal = combineSignals((ctx as any).signal, timeoutMs);
	let jev: any;
	try {
		const { provider, model } = classifier;
		if (typeof registry.getAvailableOfType === "function") {
			const available = await registry.getAvailableOfType("classifier", provider, { signal });
			jev = available?.find((m: any) => m?.provider === provider && m?.id === model);
		} else if (typeof registry.findOfType === "function") {
			jev = registry.findOfType("classifier", provider, model);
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
	/** Defaults to the classifier in dot-agents/agent-config.json. */
	classifier?: { provider: string; model: string };
}

export default function (pi: ExtensionAPI, options: VaultCaptureOptions = {}) {
	const env = options.env ?? process.env;
	if (env.PI_VAULT_CAPTURE === "0" || env.AGENT_HOOKS_DISABLE === "1") return;

	const homeDir = options.homeDir ?? homedir();
	const timeoutMs = options.timeoutMs ?? DEFAULT_TIMEOUT_MS;
	let classifier: { provider: string; model: string };
	try {
		classifier = options.classifier ?? getClassifier();
	} catch {
		return; // no readable dot-agents/agent-config.json: never guess a classifier
	}
	const classifierName = `${classifier.provider}/${classifier.model}`;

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

		const outcome = await classifyTurns(ctx, activeVault, turns, classifier, timeoutMs);
		if (outcome.status === "unavailable") {
			if (!warnedNoJev && ctx.hasUI) {
				warnedNoJev = true;
				ctx.ui.notify(`vault-capture: ${classifierName} unavailable; skipping automatic vault checks`, "warning");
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

		const outcome = await classifyTurns(ctx, activeVault, turns, classifier, timeoutMs);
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
