// Notices a pull request created without a passing pr-self-review check, and sends the run back once.
//
// On 2026-11-20 an orchestrator opened a draft PR for issue work and reported it to Bryan without
// running pr-self-review: it read the diff, reran tests and called that acceptance. Every skill on
// the path already required the review, so this extension makes the skip visible to the run itself.
//
// A bash call that runs pr-self-review's scripts/check_self_review.py with exit code 0 and `"ok": true`
// in its output records a pass for this session. A later commit makes the pass stale. A bash call that
// creates a PR (`gh pr create`, `tea pr create`, `tea pulls create` at command position) with no current
// pass marks the run; before the run settles it is continued once with a hidden instruction to review
// the exact head now. It never blocks or rewrites a tool call. The detection and reminder live in
// dot-agents/lib/self-review-core.ts, shared with the Antigravity CLI hook.
import type { ExtensionAPI } from "@earendil-works/pi-coding-agent";
import { GATE_REMINDER, recordCommand } from "../../../dot-agents/lib/self-review-core.ts";

export { commandSegments, createsPullRequest, runsVerifier } from "../../../dot-agents/lib/self-review-core.ts";

function output(event: any): string {
	const structured = event.structuredContent?.output;
	if (typeof structured === "string") return structured;
	return (event.content ?? []).map((c: any) => (c?.type === "text" ? c.text : "")).join("\n");
}

function exitCode(event: any): number | undefined {
	const code = event.structuredContent?.exit_code;
	if (typeof code === "number") return code;
	return event.isError ? 1 : undefined;
}

export default function (pi: ExtensionAPI) {
	let passed = false; // a current verifier pass in this session
	let createdUnchecked = false;
	let nudgedThisRun = false;

	pi.on("before_agent_start", async () => {
		createdUnchecked = false;
		nudgedThisRun = false;
	});

	// tool_result carries the exit code; returning nothing leaves the result untouched.
	pi.on("tool_result", async (event) => {
		const e = event as any;
		if (e.toolName !== "bash") return;
		const command = String(e.input?.command ?? "");
		if (!command) return;
		({ passed, createdUnchecked } = recordCommand({ passed, createdUnchecked }, command, exitCode(e) === 0, output(e)));
	});

	pi.on("agent_before_settle", async (event) => {
		if (nudgedThisRun || !createdUnchecked) return;
		nudgedThisRun = true;
		return {
			entries: [
				...event.entries,
				{
					type: "custom_message",
					customType: "self-review-gate",
					content: GATE_REMINDER,
					display: false,
				},
			],
			continue: true,
		};
	});
}
