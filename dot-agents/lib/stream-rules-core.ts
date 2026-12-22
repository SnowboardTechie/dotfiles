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
	/** What in the reply breaks the rule, when a pattern alone can't tell. Replaces `pattern`. */
	finds?: (text: string) => string[];
}

/** A number of 10 or more, or a smaller one named as an issue or PR ("#1 reason" is a ranking). */
const REFERENCE = /(?:^|[\s(,;:])(?:#(\d{2,})|(?:PRs?|pull requests?|issues?|close[sd]?|fix(?:e[sd])?|resolve[sd]?)\s+#(\d))\b/im;

/** The issue and PR numbers a reply mentions bare and links nowhere, in order. */
export function unlinkedReferences(text: string): string[] {
	const linked = new Set<string>();
	const words = withoutCode(text);
	for (const m of words.matchAll(/\[[^\]\n]*\]\([^)\n]*\)/g)) for (const n of m[0].matchAll(/#(\d+)\b/g)) linked.add(n[1]);
	for (const m of words.matchAll(/\/(?:issues|pulls?)\/(\d+)\b/g)) linked.add(m[1]);
	const bare = [...prose(text).matchAll(new RegExp(REFERENCE, "gim"))].map((m) => m[1] ?? m[2]);
	return [...new Set(bare)].filter((n) => !linked.has(n)).map((n) => `#${n}`);
}

export const RULES: Rule[] = [
	{
		id: "bare-issue-reference",
		// #123 on its own, unless the same reply links that number somewhere.
		pattern: REFERENCE,
		finds: unlinkedReferences,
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
		// file:// is right for local Markdown and vault notes, so only a page opened that way counts.
		pattern: /\b(https?:\/\/(localhost|127\.0\.0\.1|0\.0\.0\.0)\b|file:\/\/\S+\.html?\b)/i,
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
	return withoutCode(text).replace(/\[[^\]\n]*\]\([^)\n]*\)/g, " ");
}

function withoutCode(text: string): string {
	return text.replace(/```[\s\S]*?(```|$)/g, " ").replace(/`[^`\n]*`/g, " ");
}

/** Every rule the text breaks that hasn't fired yet for this prompt. */
export function broken(text: string, fired: ReadonlySet<string>, rules: Rule[] = RULES): Rule[] {
	const p = prose(text);
	return rules.filter((r) => !fired.has(r.id) && (r.finds ? r.finds(text).length > 0 : r.pattern.test(p)));
}

/**
 * When missing links are all that is wrong, the instruction that asks for just those links, so the
 * reply stands and Bryan doesn't read it twice. Undefined when the reply has to be written again.
 */
export function linksOnlyInstruction(hit: Rule[], text: string): string | undefined {
	if (hit.length !== 1 || hit[0].id !== "bare-issue-reference") return undefined;
	return `Your last reply stands, but it never links ${unlinkedReferences(text).join(", ")}. Add the missing links, one line each: the link and a few words on what it is. If you can't find a URL, say in plain words what the number refers to. Don't write the reply again, and don't mention this instruction. Anything else you were asked to do still stands.`;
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
