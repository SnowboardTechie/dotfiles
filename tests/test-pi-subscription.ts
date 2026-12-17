// Tests for dot-pi/agent/extensions/pi-subscription.ts (the footer's plan usage and sent time).
// Run: node --test tests/test-pi-subscription.ts
import { test } from "node:test";
import assert from "node:assert/strict";
import init, { clock, findBuiltInFooter, footerText, placeBottomRight, usageColor, usageFromMessage } from "../dot-pi/agent/extensions/pi-subscription.ts";

const at = (h: number, m: number, s = 0, day = 17) => new Date(2026, 10, day, h, m, s).getTime();
const rateLimit = (unifiedWindows: unknown) => ({
	role: "assistant",
	provider: "claude-code",
	diagnostics: [
		{ type: "claude-code.turn-relay", details: {} },
		{ type: "claude-code.rate-limit", details: { status: "allowed", rateLimitType: "seven_day", unifiedWindows } },
	],
});

test("reads unifiedWindows from the claude-code rate-limit diagnostic", () => {
	const w = { seven_day: { utilization: 0.15, resetsAt: 1795341600 } };
	assert.deepEqual(usageFromMessage(rateLimit(w)), w);
	assert.equal(usageFromMessage({ role: "assistant", diagnostics: [] }), undefined);
	assert.equal(usageFromMessage(rateLimit(undefined)), undefined);
});

test("shows five-hour and weekly usage with reset times, and the sent time to the second", () => {
	const now = at(14, 3, 27);
	const text = footerText({
		usage: {
			five_hour: { utilization: 0.123, resetsAt: at(17, 0) / 1000 },
			seven_day: { utilization: 0.01, resetsAt: at(9, 0, 0, 20) / 1000 },
		},
		sentAt: now,
		now,
	});
	assert.equal(text, "5h 12% ↻17:00 · week 1% ↻Fri 09:00 · sent 14:03:27");
});

test("a plan without a five-hour window shows only the week", () => {
	const now = at(10, 0);
	const text = footerText({ usage: { seven_day: { utilization: 0.15, resetsAt: at(12, 0) / 1000 } }, now });
	assert.equal(text, "week 15% ↻12:00");
});

test("the sent time shows without usage, and nothing shows before either", () => {
	assert.equal(footerText({ sentAt: at(8, 5, 9) }), "sent 08:05:09");
	assert.equal(footerText({}), undefined);
	assert.equal(clock(at(23, 59, 1)), "23:59:01");
});

test("the extension updates the footer on user messages and claude-code replies", async () => {
	const handlers: Record<string, Function> = {};
	init({ on: (e: string, h: Function) => (handlers[e] = h), registerCommand() {} } as any);
	const statuses: (string | undefined)[] = [];
	const ctx = {
		hasUI: true,
		ui: { setStatus: (_k: string, t: string | undefined) => statuses.push(t) },
		sessionManager: {
			getBranch: () => [
				{ type: "message", message: { role: "user", timestamp: at(9, 1, 2) } },
				{ type: "message", message: rateLimit({ seven_day: { utilization: 0.5 } }) },
			],
		},
	};
	await handlers.session_start({}, ctx);
	assert.match(statuses.at(-1)!, /week 50% · sent 09:01:02$/);
	await handlers.message_start({ message: { role: "user", timestamp: at(9, 30, 45) } }, ctx);
	assert.match(statuses.at(-1)!, /sent 09:30:45$/);
	await handlers.message_end({ message: { ...rateLimit({ five_hour: { utilization: 0.2 }, seven_day: { utilization: 0.6 } }), provider: "openai" } }, ctx);
	assert.match(statuses.at(-1)!, /week 50%/);
	await handlers.message_end({ message: rateLimit({ five_hour: { utilization: 0.2 }, seven_day: { utilization: 0.6 } }) }, ctx);
	assert.match(statuses.at(-1)!, /5h 20% · week 60% · sent 09:30:45$/);
});

test("the footer never names a subscription", () => {
	const text = footerText({ usage: { seven_day: { utilization: 0.1 } }, sentAt: at(9, 0) });
	assert.doesNotMatch(text!, /subscription|personal|work/);
});

test("each percentage is green below 50%, yellow from 50% and red from 80%", () => {
	assert.equal(usageColor(0.49), "success");
	assert.equal(usageColor(0.5), "warning");
	assert.equal(usageColor(0.79), "warning");
	assert.equal(usageColor(0.8), "error");
	const text = footerText(
		{ usage: { five_hour: { utilization: 0.2 }, seven_day: { utilization: 0.85 } }, sentAt: at(9, 0) },
		(c, t) => `<${c}>${t}</>`,
	);
	assert.equal(
		text,
		"<muted>5h </><success>20%</><dim> · </><muted>week </><error>85%</><dim> · </><muted>sent </><text>09:00:00</>",
	);
});

test("the usage goes on its own right-aligned line under Pi's two footer lines", () => {
	const lines = placeBottomRight(["~/code", "↑1k ↓2k           opus"], "week 5%", 20);
	assert.deepEqual(lines, ["~/code", "↑1k ↓2k           opus", "             week 5%"]);
});

test("the usage shares another extension's status line when it fits, and gets its own when not", () => {
	assert.deepEqual(placeBottomRight(["a", "b", "rex"], "week 5%", 20), ["a", "b", "rex          week 5%"]);
	assert.deepEqual(placeBottomRight(["a", "b", "x".repeat(15)], "week 5%", 20), ["a", "b", "x".repeat(15), "             week 5%"]);
	assert.deepEqual(placeBottomRight(["a", "b"], undefined, 20), ["a", "b"]);
});

test("finds Pi's built-in footer by its setAutoCompactEnabled method", () => {
	const footer = { render: () => ["x"], setAutoCompactEnabled() {} };
	assert.equal(findBuiltInFooter({ children: [{ children: [{ render() {} }] }, { children: [footer] }] }), footer);
	assert.equal(findBuiltInFooter({ children: [] }), undefined);
});

test("with the TUI's footer found, the extension wraps it and draws the usage bottom right", async () => {
	const handlers: Record<string, Function> = {};
	init({ on: (e: string, h: Function) => (handlers[e] = h), registerCommand() {} } as any);
	const builtIn = { render: () => ["~/code", "stats"], setAutoCompactEnabled() {} };
	let renders = 0;
	const tui = { children: [{ children: [builtIn] }], requestRender: () => renders++ };
	let footer: any;
	const statuses: (string | undefined)[] = [];
	const ctx = {
		hasUI: true,
		ui: {
			setStatus: (_k: string, t: string | undefined) => statuses.push(t),
			setWidget: (_k: string, f: any) => typeof f === "function" && f(tui, {}),
			setFooter: (f: any) => (footer = f(tui, { fg: (_c: string, t: string) => t })),
		},
		sessionManager: { getBranch: () => [{ type: "message", message: rateLimit({ seven_day: { utilization: 0.5 } }) }] },
	};
	await handlers.session_start({}, ctx);
	assert.deepEqual(statuses, []);
	assert.deepEqual(footer.render(20), ["~/code", "stats", "            week 50%"]);
	await handlers.message_end({ message: rateLimit({ seven_day: { utilization: 0.6 } }) }, ctx);
	assert.equal(renders, 2);
	assert.equal(footer.render(20).at(-1), "            week 60%");
});

test("on a narrow terminal the usage drops whole groups from the left rather than overflow", () => {
	const parts = { usage: { five_hour: { utilization: 0.2 }, seven_day: { utilization: 0.3 } }, sentAt: at(9, 0) };
	assert.equal(footerText(parts, undefined, 80), "5h 20% · week 30% · sent 09:00:00");
	assert.equal(footerText(parts, undefined, 25), "week 30% · sent 09:00:00");
	assert.equal(footerText(parts, undefined, 14), "sent 09:00:00");
	assert.equal(footerText(parts, undefined, 5), undefined);
});
