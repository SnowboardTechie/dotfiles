// Rules that cost nothing until a reply breaks them, after oh-my-pi's "time-traveling
// stream rules". Each rule is a pattern for something Bryan keeps correcting in Pi's
// replies. When a finished reply to him matches one, the reply is dropped from the
// model's context, the rule is added in its place, and Pi asks for the reply again.
//
// Unlike oh-my-pi this checks the finished reply instead of aborting mid-stream: an
// aborted run in Pi is a hard stop with no continuation, and the turn_end boundary can
// replace a reply and continue in one step. The bad reply has already been shown, so
// Bryan sees it followed by the corrected one, with a note naming the rule.
//
// Only replies with no tool calls are checked: those are the answers Bryan reads, and
// dropping a reply that called tools would orphan its tool results. Code blocks, inline
// code and Markdown link text are ignored, so quoting a pattern never trips it. Every
// rule the reply breaks goes into one retry, since fixing one at a time let a later
// retry undo an earlier fix. Each rule fires at most once per prompt, so a reply that
// still matches after the retry is kept rather than looped on. A reply whose only fault is an
// unlinked issue or PR number stays, and Pi is asked for just the missing links.
// AGENT_HOOKS_DISABLE=1 (cold reviewers) turns this off. The rules themselves live in
// dot-agents/lib/stream-rules-core.ts, shared with the Antigravity CLI hook.
import type { ExtensionAPI } from "@earendil-works/pi-coding-agent";
import { broken, linksOnlyInstruction, retryInstruction, RULES, type Rule } from "../../../dot-agents/lib/stream-rules-core.ts";

export { broken, prose, retryInstruction, RULES, type Rule } from "../../../dot-agents/lib/stream-rules-core.ts";

function replyText(message: any): string {
	if (!message || message.role !== "assistant") return "";
	const c = message.content;
	if (typeof c === "string") return c;
	if (!Array.isArray(c)) return "";
	return c.filter((x: any) => x?.type === "text").map((x: any) => x.text ?? "").join("\n");
}

function hasToolCalls(message: any): boolean {
	return Array.isArray(message?.content) && message.content.some((x: any) => x?.type === "toolCall");
}

export default function (pi: ExtensionAPI, rules: Rule[] = RULES) {
	if (process.env.AGENT_HOOKS_DISABLE === "1") return; // cold reviewers: nobody reads their chat
	let fired = new Set<string>();

	pi.on("before_agent_start", async (event) => {
		if (event.messageType === "user") fired = new Set();
	});

	pi.on("turn_end", async (event, ctx) => {
		if (event.outcome !== "completed" || event.toolResults.length > 0 || hasToolCalls(event.message)) return;
		const text = replyText(event.message);
		const hit = broken(text, fired, rules);
		if (hit.length === 0) return;
		for (const r of hit) fired.add(r.id);
		const ids = hit.map((r) => r.id);
		const linksOnly = linksOnlyInstruction(hit, text);
		if (ctx.hasUI) ctx.ui.notify(`Stream rules ${ids.join(", ")}: asking for ${linksOnly ? "the missing links" : "the reply again"}`, "warning");
		return {
			entries: [
				...event.entries,
				...(linksOnly ? [] : [{ type: "context_edit" as const, targetId: event.messageEntryId, replacement: null }]),
				{
					type: "custom_message",
					customType: "stream-rule",
					content: linksOnly ?? retryInstruction(hit),
					display: false,
					details: { rules: ids },
				},
			],
			continue: true,
		};
	});
}
