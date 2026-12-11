// Shows the Claude plan's usage and when the last message was sent, in the footer.
// There is one Claude login: Claude Code's default (~/.claude). Nothing here picks or names a
// subscription; the personal subscription and its ~/.claude-personal login were retired in 2026-12.
//   footer: "5h 12% ↻17:00 · week 15% ↻Fri 09:00 · sent 14:03:27"
//     The usage comes from the `claude-code.rate-limit` diagnostic pi-claude-code puts on each
//     assistant message (Claude Code's rate_limit_event, unifiedWindows), so it appears after the
//     first claude-code reply (or from the resumed history). A plan without a five-hour window
//     shows only the week. "sent" is when the last user message was sent, local time to the second.
//   /subscription:  the account Claude Code reports for the login
import type { ExtensionAPI } from "@earendil-works/pi-coding-agent";

type Window = { utilization?: number; resetsAt?: number };
export type Usage = Record<string, Window>;

/** The rate-limit windows on an assistant message's claude-code diagnostic, if any. */
export function usageFromMessage(message: any): Usage | undefined {
	const diags = Array.isArray(message?.diagnostics) ? message.diagnostics : [];
	for (let i = diags.length - 1; i >= 0; i--) {
		const d = diags[i];
		if (d?.type !== "claude-code.rate-limit") continue;
		const w = d.details?.unifiedWindows;
		if (w && typeof w === "object") return w as Usage;
	}
	return undefined;
}

const pad = (n: number) => String(n).padStart(2, "0");
export function clock(ms: number): string {
	const d = new Date(ms);
	return `${pad(d.getHours())}:${pad(d.getMinutes())}:${pad(d.getSeconds())}`;
}

function resetLabel(sec: number, now: number): string {
	const d = new Date(sec * 1000);
	const hm = `${pad(d.getHours())}:${pad(d.getMinutes())}`;
	if (new Date(now).toDateString() === d.toDateString()) return hm;
	return `${d.toLocaleDateString("en-US", { weekday: "short" })} ${hm}`;
}

function windowLabel(label: string, w: Window | undefined, now: number): string | undefined {
	if (!w || typeof w.utilization !== "number") return undefined;
	const pct = `${label} ${Math.round(w.utilization * 100)}%`;
	return typeof w.resetsAt === "number" ? `${pct} ↻${resetLabel(w.resetsAt, now)}` : pct;
}

export function footerText(parts: { usage?: Usage; sentAt?: number; now?: number }): string | undefined {
	const now = parts.now ?? Date.now();
	const out: string[] = [];
	if (parts.usage) {
		for (const [key, label] of [["five_hour", "5h"], ["seven_day", "week"]] as const) {
			const text = windowLabel(label, parts.usage[key], now);
			if (text) out.push(text);
		}
	}
	if (parts.sentAt) out.push(`sent ${clock(parts.sentAt)}`);
	return out.length ? out.join(" · ") : undefined;
}

export default function (pi: ExtensionAPI) {
	let usage: Usage | undefined;
	let sentAt: number | undefined;

	const render = (ctx: { hasUI: boolean; ui: { setStatus(key: string, text: string | undefined): void } }) => {
		if (ctx.hasUI) ctx.ui.setStatus("subscription", footerText({ usage, sentAt }));
	};

	pi.on("session_start", async (_event, ctx) => {
		// A resumed session: the last user message's time and the last usage seen.
		usage = undefined;
		sentAt = undefined;
		for (const entry of ctx.sessionManager.getBranch() as any[]) {
			const m = entry?.type === "message" ? entry.message : undefined;
			if (m?.role === "user" && typeof m.timestamp === "number") sentAt = m.timestamp;
			if (m?.role === "assistant" && m.provider === "claude-code") usage = usageFromMessage(m) ?? usage;
		}
		render(ctx);
	});

	pi.on("message_start", async (event, ctx) => {
		const m = event.message as any;
		if (m?.role !== "user") return;
		sentAt = typeof m.timestamp === "number" ? m.timestamp : Date.now();
		render(ctx);
	});

	pi.on("message_end", async (event, ctx) => {
		const m = event.message as any;
		if (m?.role !== "assistant" || m.provider !== "claude-code") return;
		const next = usageFromMessage(m);
		if (!next) return;
		usage = next;
		render(ctx);
	});

	pi.registerCommand("subscription", {
		description: "Show the Claude account this session uses",
		handler: async (_args, ctx) => {
			const env = { ...process.env };
			delete env.CLAUDE_CONFIG_DIR;
			delete env.PI_CLAUDE_CODE_CONFIG_DIR;
			let account = "account unknown";
			try {
				const { execFileSync } = await import("node:child_process");
				const out = execFileSync("claude", ["auth", "status", "--json"], { env, timeout: 15000, encoding: "utf8" });
				const s = JSON.parse(out);
				if (s.loggedIn) {
					const org = s.orgName && !String(s.orgName).includes(s.email) ? s.orgName : undefined;
					account = [s.email, org, s.subscriptionType].filter(Boolean).join(", ");
				} else {
					account = "not logged in";
				}
			} catch (err) {
				account = `claude auth status failed: ${(err as Error).message.split("\n")[0]}`;
			}
			const line = `Claude: ${account}`;
			if (ctx.hasUI) ctx.ui.notify(line, "info");
			else console.log(line);
		},
	});
}
