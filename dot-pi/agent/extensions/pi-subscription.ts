// Shows the Claude plan's usage and when the last message was sent, in the footer's bottom-right corner.
// There is one Claude login: Claude Code's default (~/.claude). Nothing here picks or names a
// subscription; the personal subscription and its ~/.claude-personal login were retired in 2026-12.
//   footer: "5h 12% ↻17:00 · week 15% ↻Fri 09:00 · sent 14:03:27", right-aligned on the last line
//     The usage comes from the `claude-code.rate-limit` diagnostic pi-claude-code puts on each
//     assistant message (Claude Code's rate_limit_event, unifiedWindows), so it appears after the
//     first claude-code reply (or from the resumed history). A plan without a five-hour window
//     shows only the week. "sent" is when the last user message was sent, local time to the second.
//     Each percentage is green below 50%, yellow from 50% and red from 80%.
//     Pi puts extension statuses on their own left-aligned line, so this wraps Pi's built-in footer
//     (found through the TUI, drawn unchanged) and right-aligns the text on its last line. Where the
//     built-in footer can't be found (RPC mode, or a Pi that changed it), it falls back to setStatus.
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

// Width on screen of a footer line: escape sequences take none. The footer's text is single-width
// (the tests run under plain Node, so no pi-tui import).
const ANSI = /\x1b\[[0-9;]*m|\x1b\]8;[^\x07]*\x07/g;
const visibleWidth = (s: string) => [...s.replace(ANSI, "")].length;

type Color = "success" | "warning" | "error" | "muted" | "dim" | "text";
type Segment = { text: string; color: Color };
type Style = (color: Color, text: string) => string;

export function usageColor(utilization: number): Color {
	if (utilization >= 0.8) return "error";
	if (utilization >= 0.5) return "warning";
	return "success";
}

function windowSegments(label: string, w: Window | undefined, now: number): Segment[] | undefined {
	if (!w || typeof w.utilization !== "number") return undefined;
	const out: Segment[] = [
		{ text: `${label} `, color: "muted" },
		{ text: `${Math.round(w.utilization * 100)}%`, color: usageColor(w.utilization) },
	];
	if (typeof w.resetsAt === "number") out.push({ text: ` ↻${resetLabel(w.resetsAt, now)}`, color: "dim" });
	return out;
}

/** The footer's groups (each window, then sent), each a run of colored segments. */
function footerGroups(parts: { usage?: Usage; sentAt?: number; now?: number }): Segment[][] {
	const now = parts.now ?? Date.now();
	const out: Segment[][] = [];
	if (parts.usage) {
		for (const [key, label] of [["five_hour", "5h"], ["seven_day", "week"]] as const) {
			const segs = windowSegments(label, parts.usage[key], now);
			if (segs) out.push(segs);
		}
	}
	if (parts.sentAt) out.push([{ text: "sent ", color: "muted" }, { text: clock(parts.sentAt), color: "text" }]);
	return out;
}

/**
 * The footer text, colored by `style` (plain when none is given). Given `maxWidth`, it drops whole
 * groups from the left (the five-hour window first) until it fits, and returns undefined if none fit:
 * Pi stops on any line wider than the terminal.
 */
export function footerText(
	parts: { usage?: Usage; sentAt?: number; now?: number },
	style?: Style,
	maxWidth?: number,
): string | undefined {
	const paint: Style = style ?? ((_c, t) => t);
	const groups = footerGroups(parts);
	const plainWidth = (gs: Segment[][]) => gs.reduce((n, g) => n + g.reduce((m, s) => m + [...s.text].length, 0), 0) + 3 * (gs.length - 1);
	while (maxWidth !== undefined && groups.length && plainWidth(groups) > maxWidth) groups.shift();
	if (!groups.length) return undefined;
	return groups.map((g) => g.map((s) => paint(s.color, s.text)).join("")).join(paint("dim", " · "));
}

/** Right-align `right` on the last of `lines`, or on a line of its own when it doesn't fit there. */
export function placeBottomRight(lines: readonly string[], right: string | undefined, width: number): string[] {
	const out = [...lines];
	if (!right) return out;
	const rightWidth = visibleWidth(right);
	// Pi's stats line already carries the model on its right, so only join an extension-status line.
	const last = out.length > 2 ? out[out.length - 1] : undefined;
	if (last !== undefined && visibleWidth(last) + 2 + rightWidth <= width) {
		out[out.length - 1] = last + " ".repeat(width - visibleWidth(last) - rightWidth) + right;
		return out;
	}
	return [...out, " ".repeat(width - rightWidth) + right];
}

type Renderable = { render(width: number): readonly string[]; invalidate?(): void };

/** Pi's built-in footer among the TUI's containers: the component with setAutoCompactEnabled. */
export function findBuiltInFooter(tui: any): Renderable | undefined {
	for (const child of tui?.children ?? []) {
		for (const c of child?.children ?? []) {
			if (typeof c?.setAutoCompactEnabled === "function" && typeof c.render === "function") return c;
		}
	}
	return undefined;
}

export default function (pi: ExtensionAPI) {
	let usage: Usage | undefined;
	let sentAt: number | undefined;
	// Set while this extension's footer is installed; reset on every session_start, since Pi
	// restores its own footer when it reloads or switches sessions.
	let tui: { requestRender(): void } | undefined;
	// Pi's own footer, kept in case a later session_start finds this extension's footer in its place.
	let builtIn: Renderable | undefined;

	const install = (ctx: any) => {
		if (typeof ctx.ui.setWidget !== "function" || typeof ctx.ui.setFooter !== "function") return false;
		let found: any;
		// The only way an extension reaches the TUI before replacing the footer: a widget's factory.
		ctx.ui.setWidget("subscription-footer-probe", (t: any) => {
			found = t;
			builtIn = findBuiltInFooter(t) ?? builtIn;
			return { render: () => [], invalidate() {} };
		});
		ctx.ui.setWidget("subscription-footer-probe", undefined);
		if (!builtIn || !found) return false;
		const inner = builtIn;
		ctx.ui.setFooter((_t: any, theme: any) => ({
			invalidate: () => inner.invalidate?.(),
			render: (width: number) =>
				placeBottomRight(inner.render(width), footerText({ usage, sentAt }, (c, s) => theme.fg(c, s), width), width),
		}));
		tui = found;
		return true;
	};

	const render = (ctx: any) => {
		if (!ctx.hasUI) return;
		if (tui) return tui.requestRender();
		ctx.ui.setStatus("subscription", footerText({ usage, sentAt }));
	};

	pi.on("session_start", async (_event, ctx) => {
		// A resumed session: the last user message's time and the last usage seen.
		usage = undefined;
		sentAt = undefined;
		tui = undefined;
		for (const entry of ctx.sessionManager.getBranch() as any[]) {
			const m = entry?.type === "message" ? entry.message : undefined;
			if (m?.role === "user" && typeof m.timestamp === "number") sentAt = m.timestamp;
			if (m?.role === "assistant" && m.provider === "claude-code") usage = usageFromMessage(m) ?? usage;
		}
		if (ctx.hasUI) install(ctx);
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
