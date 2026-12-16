// Noticing a pull request created without a passing pr-self-review check, shared by every harness.
//
// On 2026-11-20 an orchestrator opened a draft PR for issue work and reported it to Bryan without
// running pr-self-review. A shell call that runs pr-self-review's scripts/check_self_review.py with
// exit code 0 and `"ok": true` in its output records a pass. A later commit makes the pass stale. A
// shell call that creates a PR (`gh pr create`, `tea pr create`, `tea pulls create` at command
// position) with no current pass marks the run, and the harness continues it once with GATE_REMINDER.
//
// Used by dot-pi/agent/extensions/self-review-gate.ts (Pi) and dot-agents/hooks/agy-guardrails-hook.ts
// (Antigravity CLI).

// The script as the program, or as the script argument of python/uv.
const VERIFIER = /^(?:\w+=\S*\s+)*(?:(?:\S*\/)?(?:python3?|uv\s+run(?:\s+python3?)?)\s+(?:-\S+\s+)*)?\S*check_self_review\.py\b/;
const CREATE = /^(?:\w+=\S*\s+)*(?:gh\s+pr\s+create|tea\s+(?:pr|pulls?)\s+create)\b/;
const COMMIT = /^(?:\w+=\S*\s+)*git\s+(?:-\S+\s+(?:\S+\s+)?)*commit\b/;

/** The command's segments at command position, with heredoc bodies, comments and plain quoted text removed. */
export function commandSegments(command: string): string[] {
	const stripped = command
		.replace(/<<-?\s*(['"]?)(\w+)\1[^\n]*\n[\s\S]*?\n\s*\2\s*(?=\n|$)/g, "") // heredoc bodies
		.replace(/'[^']*'/g, "''") // single-quoted text never runs
		.replace(/"(?:[^"\\$`]|\\.)*"/g, '""') // double-quoted text without a substitution never runs
		.replace(/(^|\s)#[^\n]*/g, "$1"); // comments
	return stripped
		.split(/\$\(|`|&&|\|\||[;|&\n(){}]|\b(?:then|do|else)\b/)
		.map((s) => s.replace(/^[\s"!]+/, "").trim())
		.filter(Boolean);
}

export function createsPullRequest(command: string): boolean {
	return commandSegments(command).some((s) => CREATE.test(s));
}

export function runsVerifier(command: string): boolean {
	return commandSegments(command).some((s) => VERIFIER.test(s));
}

export function commits(command: string): boolean {
	return commandSegments(command).some((s) => COMMIT.test(s));
}

/** Whether the verifier's output reports a pass (`"ok": true`). */
export function verifierOutputPassed(output: string): boolean {
	return /"ok":\s*true/.test(output);
}

export interface SelfReviewState {
	/** A current verifier pass. */
	passed: boolean;
	/** A PR was created while there was no current pass. */
	createdUnchecked: boolean;
}

/**
 * Apply one shell call to the state. `succeeded` is whether the call exited 0; `output` is its output
 * when the harness has it, or undefined when it doesn't (then exit 0 alone counts as a verifier pass,
 * since check_self_review.py exits 0 only with `"ok": true`).
 */
export function recordCommand(state: SelfReviewState, command: string, succeeded: boolean, output?: string): SelfReviewState {
	const verifierPassed = runsVerifier(command) && succeeded && (output === undefined || verifierOutputPassed(output));
	let { passed, createdUnchecked } = state;
	if (commits(command)) passed = false;
	if (verifierPassed) passed = true;
	if (createsPullRequest(command) && !passed) createdUnchecked = true;
	return { passed, createdUnchecked };
}

export const GATE_REMINDER =
	"This run created a pull request without a passing self-review check: no bash call ran pr-self-review's scripts/check_self_review.py with exit 0 on the current head before the PR was created. Load the pr-self-review skill and read it in full, run it on the exact head of that PR now (a diff read, a passing build or a reviewer given a hand-written brief is not that review), then run check_self_review.py with the state directory, worktree and base. Do not tell Bryan the PR is ready to look at until the verifier exits 0, and when you report, quote its readiness line.";
