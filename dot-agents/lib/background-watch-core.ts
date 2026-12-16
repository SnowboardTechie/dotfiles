// Keeping an orchestrator attached to the background agents it starts (coding-agent-handoff-supervision),
// shared by every harness.
//
// A shell call starts or prompts a background agent when it opens a Rex pane with `--session-id`,
// types into one with `rex send`, or runs pr-self-review's `dual_review_runner.py launch|send` for a
// reviewer that lives in a Rex pane. Reviewers whose configured surface is `headless` (in
// dot-agents/agent-config.json) run to completion inside the runner and need no watch, as do runs with
// `--dry-run` or `--headless`. A shell call running rex_wait.sh (or another wait-*.sh) is a watch.
//
// Used by dot-pi/agent/extensions/background-agent-watch.ts (Pi) and
// dot-agents/hooks/agy-guardrails-hook.ts (Antigravity CLI).
import { existsSync, realpathSync } from "node:fs";
import { dirname, join } from "node:path";
import { fileURLToPath } from "node:url";
import { getReviewers, type ReviewerConfig } from "./agent-config.ts";

const WAIT_SCRIPT = join("dot-agents", "skills", "coding-agent-handoff-supervision", "scripts", "rex_wait.sh");

/**
 * The skill's rex_wait.sh in the repository holding `fromFile` (default: this module). Symlinks are
 * resolved first, so an extension linked into ~/.pi/agent/extensions still finds its repository.
 */
export function waitScript(fromFile: string = fileURLToPath(import.meta.url)): string {
	const start = dirname(realpathSync(fromFile));
	for (let dir = start; ; dir = dirname(dir)) {
		const candidate = join(dir, WAIT_SCRIPT);
		if (existsSync(candidate)) return candidate;
		if (dirname(dir) === dir) break;
	}
	// <repo>/dot-agents/lib/<file> fallback, so the path stays predictable even if the script moved.
	return join(dirname(dirname(start)), WAIT_SCRIPT);
}

/** A shell command that runs a watch: rex_wait.sh or another wait-*.sh / wait_*.sh script. */
export function runsWait(command: string): boolean {
	return /\b(rex_wait|wait[-_][\w-]*)\.sh\b/.test(command);
}

type Reviewers = Record<string, Pick<ReviewerConfig, "surface">>;

/** The reviewers in dot-agents/agent-config.json (or AGENT_CONFIG_PATH in env); none when it can't be read. */
export function configuredReviewers(env: Record<string, string | undefined> = process.env): Reviewers {
	try {
		return getReviewers(undefined, env);
	} catch {
		return {}; // no readable config: every reviewer counts as a Rex pane, so the watch is never skipped
	}
}

/** A shell command that starts a background agent in a Rex pane or types a turn into one. */
export function startsOrPromptsBackgroundAgent(command: string, reviewers?: Reviewers): boolean {
	if (runsDualReviewer(command, reviewers)) return true;
	const rex = /(\brex\b|\$\{?REX\}?)/.test(command);
	if (!rex) return false;
	const opensPane = /--session-id\b/.test(command) && /\b(window new|split)\b/.test(command);
	return opensPane || typesIntoPane(command);
}

// `rex send` (or `"$REX" send`, never `send-key`), with or without `-s`, `-b`, `-w` and a `--` before the text.
const REX_SEND = /(?:\brex\b|\$\{?REX\}?)["']?\s+send(?![-\w])/g;
const SEND_OPTIONS = /^(?:\s+(?:-[sbwS]|--(?:session|block|window|server))(?:=|\s+)(?:"[^"]*"|'[^']*'|\S+))*(?:\s+--(?=\s))?\s+/;

/** A `rex send` that types a turn, not `/quit` or `/exit` to close the pane. */
export function typesIntoPane(command: string): boolean {
	for (const match of command.matchAll(REX_SEND)) {
		const rest = command.slice((match.index ?? 0) + match[0].length);
		const options = SEND_OPTIONS.exec(rest);
		const text = options ? rest.slice(options[0].length) : rest.trimStart();
		if (!/^["']?\/(quit|exit)\b/.test(text)) return true;
	}
	return false;
}

/**
 * pr-self-review's `dual_review_runner.py launch` or `send` that opens or types into a live Rex pane.
 * A `--reviewer <name>` whose configured surface is `headless` never counts; an unknown or omitted
 * reviewer does. `reviewers` defaults to the ones in dot-agents/agent-config.json.
 */
export function runsDualReviewer(command: string, reviewers?: Reviewers): boolean {
	const unfolded = command.replace(/\\\r?\n/g, " ");
	const runners = ["dual_review_runner\\.py[\"']?"];
	for (const [, name] of unfolded.matchAll(/\b([A-Za-z_]\w*)=["']?[^\s;&|"']*dual_review_runner\.py["']?(?=$|[\s;&|])/g)) {
		runners.push(`\\$\\{?${name}\\}?["']?`);
	}
	const calls = [...unfolded.matchAll(new RegExp(`(?:${runners.join("|")})\\s+(launch|send)\\b([^\\n;&|]*)`, "g"))];
	let known: Reviewers | undefined = reviewers;
	return calls.some(([, , rest]) => {
		if (/(^|\s)--(dry-run|headless)\b/.test(rest)) return false;
		const name = /(?:^|\s)--reviewer(?:=|\s+)["']?([^\s"']+)/.exec(rest)?.[1];
		if (!name) return true;
		known ??= configuredReviewers();
		return known[name]?.surface !== "headless";
	});
}

export const OUTCOMES: Record<number, string> = {
	0: "settled: the turn ended and the completion report's last section has its Divergence: line. Read the completion report and the changes now.",
	1: "reached its cap without settling. Read the background agent's pane and decide; arm a new watch if it is still working.",
	2: "the turn ended with no finished completion report for ten minutes: the background agent is asking something or stopped early. Read its pane.",
	3: "the turn halted without ending (unanswered for eight minutes, often a safety-filter stop). Read its pane and send one short continuation.",
};

/** The message that wakes an orchestrator when a watch ends. */
export function watchResultMessage(label: string, exit: number, completionReport: string, transcript: string, output: string): string {
	const outcome = OUTCOMES[exit] ?? `exited ${exit}.`;
	return `Background agent ${label}: ${outcome}\nCompletion report: ${completionReport}\nTranscript: ${transcript}\n${output.trim()}`;
}

export const UNWATCHED_NEED = "This run started or prompted a background agent, and no watch_background_agent is running.";

export function unsettledNeed(labels: string[]): string {
	return `A watch ended without the background agent settling and was not re-armed or released: ${labels.join(", ")}.`;
}

/** Pi's nudge: arm watch_background_agent before the run settles. */
export function watchNudge(needs: string[]): string {
	return `${needs.join(" ")}\nBefore you stop, call watch_background_agent for every background agent with a turn in flight (one call each: its transcript, its completion report path and, for a correction, the correction's heading as marker). It returns at once and wakes you when the background agent settles, so you can still reply to Bryan. For a background agent that is closed or settled and accepted, call watch_background_agent with release: true. Never tell Bryan nothing will wake you.`;
}

/** The Antigravity CLI's nudge: watch with a background run_command on rex_wait.sh. */
export function backgroundCommandWatchNudge(script: string = waitScript()): string {
	return `This run started or prompted a background agent, and no watch is running. Before you stop, watch every background agent with a turn in flight: start a background run_command on \`${script} <transcript> <completion-report> [cap-seconds] [marker]\` (one per background agent: its transcript, its completion report path, optionally a cap in seconds (default 14400) and, for a correction, the correction's heading as marker). It wakes you when the background agent settles, so you can still reply to Bryan. Never tell Bryan nothing will wake you.`;
}
