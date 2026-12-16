// Stream rules shared by every harness: patterns for things Bryan keeps correcting in replies, after
// oh-my-pi's "time-traveling stream rules". A harness adapter checks a finished reply with `broken()`
// and asks for the reply again with `retryInstruction()`. Code blocks, inline code and Markdown link
// text are ignored, so quoting a pattern never trips a rule. Each rule fires at most once per prompt:
// the adapter keeps the `fired` set and resets it on each new user prompt.
//
// Used by dot-pi/agent/extensions/stream-rules.ts (Pi) and dot-agents/hooks/agy-guardrails-hook.ts
// (Antigravity CLI).

export interface Rule {
	id: string;
	pattern: RegExp;
	/** What the model is told when the rule fires. */
	instruction: string;
}

export const RULES: Rule[] = [
	{
		id: "bare-issue-reference",
		// #123 on its own; "[#123](url)" is removed before matching.
		pattern: /(^|[\s(,;:])#\d+\b/m,
		instruction:
			"Never leave a bare issue or PR number like #123. Link each one ([#123](url) or a full URL) and say in a few words what it is. If you don't know the URL, find it, or name the thing in plain words instead of the number.",
	},
	{
		id: "coined-label",
		// "lane A", "track B", "probe 3": labels of the agent's own making.
		pattern: /\b([Ll]ane|[Tt]rack|[Pp]robe|[Ww]orker)\s+([A-Z]|\d+)\b/,
		instruction:
			"Don't use labels of your own making such as \"track B\" or \"probe 3\". Call each work item, session or agent what it is in the project's own words.",
	},
	{
		id: "local-web-link",
		pattern: /\b(https?:\/\/(localhost|127\.0\.0\.1|0\.0\.0\.0)\b|file:\/\/)/i,
		instruction:
			"Web views go to Bryan as a tailnet-only `tailscale serve` HTTPS URL on this Mac's ts.net name, never a localhost or file:// link. Serve it that way and check it loads before sharing.",
	},
	{
		id: "done-with-loose-ends",
		pattern: /^\s*(\*\*)?yes\b[\s\S]*\b(loose ends?|one (more )?(cleanup|thing)|still (open|pending))\b/i,
		instruction:
			"Never answer \"yes\" to whether work is done while part of the task is still open. If you can finish it, finish it now and then answer. Otherwise start with \"No\" and name only what needs Bryan, one line each.",
	},
];

/** The prose of a reply: code and link text removed, so only what Bryan reads as words is checked. */
export function prose(text: string): string {
	return text
		.replace(/```[\s\S]*?(```|$)/g, " ")
		.replace(/`[^`\n]*`/g, " ")
		.replace(/\[[^\]\n]*\]\([^)\n]*\)/g, " ");
}

/** Every rule the text breaks that hasn't fired yet for this prompt. */
export function broken(text: string, fired: ReadonlySet<string>, rules: Rule[] = RULES): Rule[] {
	const p = prose(text);
	return rules.filter((r) => !fired.has(r.id) && r.pattern.test(p));
}

/**
 * The instruction that asks for a reply again. `withdrawn` says whether the harness removed the bad
 * reply from context (Pi can; Antigravity's Stop hook cannot, so it asks for a corrected follow-up).
 */
export function retryInstruction(hit: Rule[], withdrawn = true): string {
	const said = hit.length === 1 ? "a standing rule" : "standing rules";
	const rules = hit.map((r) => `- ${r.instruction}`).join("\n");
	if (withdrawn) {
		return `Your last reply broke ${said} and was withdrawn.\n${rules}\nWrite the whole reply again, following every rule above. Don't mention the rules or the withdrawn reply.`;
	}
	return `Your last reply broke ${said}.\n${rules}\nWrite the whole reply again, following every rule above, so the corrected reply stands on its own. Don't mention the rules or the earlier reply.`;
}
