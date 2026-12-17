// Tests for dot-pi/agent/extensions/pi-rex.ts (Rex briefing and pane/tab/session naming).
// Run: node --test tests/test-pi-rex.ts
import { test } from "node:test";
import assert from "node:assert/strict";
import { chmodSync, mkdirSync, mkdtempSync, symlinkSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { dirname, join, resolve } from "node:path";
import { fileURLToPath } from "node:url";
import init, { applyNames, briefing, discoverRexServer, fileClaims, findReference, locate, namerPrompt, ollamaNamer, parseRexServerListen, withReference, renameRule, placeholder, requestText, rexCommand, rexEnv, rexRunner, shortSlug, slug, title, wordsNames, type Claims, type Namer, type Run, type TitleReader, type Wanted } from "../dot-pi/agent/extensions/pi-rex.ts";

const S = "session:1";
const B = "block:2";
const W = "window:3";

function view(session: string, tab: string, pane: string, extraTabs = 0) {
	const windows: unknown[] = [{ window_id: W, label: tab, layers: [{ blocks: [{ block_id: "block:other", label: "shell" }, { block_id: B, label: pane }] }] }];
	for (let i = 0; i < extraTabs; i++) windows.push({ window_id: `window:x${i}`, label: "Other", layers: [{ blocks: [] }] });
	return { session_id: S, label: session, windows };
}

function fakeRex(v: unknown, fail: string[] = []) {
	const calls: string[][] = [];
	const run: Run = async (args) => {
		calls.push(args);
		if (args[1] === "inspect") return { code: 0, stdout: JSON.stringify(v) };
		if (args[0] === "__internal") return { code: 0, stdout: "You're running in a Rex terminal.\n\nUse the `rex` command.\n\nThe Rex setup for this agent is out of date. Suggest running `rex skill setup`\nto update it.\n" };
		return { code: fail.includes(args[0]) ? 1 : 0, stdout: "" };
	};
	return { run, calls, renames: () => calls.filter((c) => c[1] === "rename") };
}

function memoryClaims(taken: string[] = []): Claims {
	const set = new Set(taken);
	return { has: (id) => set.has(id), take: (id) => !set.has(id) && !!set.add(id), release: (id) => void set.delete(id) };
}

test("placeholders are Rex's generated labels and the /split launcher's names", () => {
	for (const l of ["dawn-canyon", "wandering-bay"]) assert.ok(placeholder.session(l), l);
	for (const l of ["Pi Durable", "Pi > Hermes", "PiRex", "Containerize Pi?", "planning-agents-vms", "work"]) assert.ok(!placeholder.session(l), l);
	assert.ok(placeholder.tab("Window 1bd453b0"));
	for (const l of ["Subscription Rename", "PiRex", "Window"]) assert.ok(!placeholder.tab(l), l);
	for (const l of ["shell", "split-ab12", "fork-0001"]) assert.ok(placeholder.pane(l), l);
	for (const l of ["w31-9", "relay-tests", "pi-next", "w31-9-review"]) assert.ok(!placeholder.pane(l), l);
});

test("names are cleaned for the level they go to", () => {
	assert.equal(slug("Rex Naming!"), "rex-naming");
	assert.equal(slug("w31-9-review"), "w31-9-review");
	assert.equal(slug("--"), "");
	assert.equal(title("  Pi  Rex\nNaming "), "Pi Rex Naming");
	assert.equal(title("--help"), "help");
	assert.ok(title("x".repeat(90)).length <= 40);
});

test("rex is found through REX_BIN_DIR when it is not on PATH", () => {
	assert.equal(rexCommand({ REX_BIN_DIR: "/r/MacOS" }), "/r/MacOS/rex");
	assert.equal(rexCommand({}), "rex");
});

test("a pane is located with its tab, session and tab count", () => {
	assert.deepEqual(locate(view("dawn-canyon", "Window 1bd453b0", "shell", 2), B), { sessionId: S, session: "dawn-canyon", windowId: W, tab: "Window 1bd453b0", pane: "shell", tabs: 3 });
	assert.equal(locate(view("a", "b", "c"), "block:gone"), undefined);
	assert.equal(locate(undefined, B), undefined);
});

test("a fresh session gets all three names, in Rex's rename commands", async () => {
	const rex = fakeRex(view("dawn-canyon", "Window 1bd453b0", "shell"));
	const report = await applyNames(rex.run, S, B, { pane: "Rex Naming", tab: "PiRex", session: "PiRex" }, memoryClaims());
	assert.deepEqual(rex.renames(), [
		["block", "rename", "-s", S, B, "rex-naming"],
		["window", "rename", "-s", S, W, "PiRex"],
		["session", "rename", S, "PiRex"],
	]);
	assert.deepEqual(report, ['pane: renamed to "rex-naming"', 'tab: renamed to "PiRex"', 'session: renamed to "PiRex"']);
});

test("names the user or a launcher set are kept", async () => {
	const rex = fakeRex(view("Pi > Hermes", "Subscription Rename", "w31-9"));
	const report = await applyNames(rex.run, S, B, { pane: "x", tab: "Y", session: "Z" }, memoryClaims());
	assert.deepEqual(rex.renames(), []);
	assert.deepEqual(report, ['pane: kept "w31-9" (already named)', 'tab: kept "Subscription Rename" (already named)', 'session: kept "Pi > Hermes" (already named)']);
});

test("only the first agent names the session", async () => {
	const claims = memoryClaims();
	const first = fakeRex(view("dawn-canyon", "Window 1bd453b0", "shell"));
	await applyNames(first.run, S, B, { session: "Pi Durable" }, claims);
	assert.deepEqual(first.renames(), [["session", "rename", S, "Pi Durable"]]);
	// The user then restores Rex's generated label; a second agent still stays out.
	const second = fakeRex(view("dawn-canyon", "Window 1bd453b0", "split-ab12"));
	const report = await applyNames(second.run, S, B, { pane: "review", tab: "Review", session: "Other" }, claims);
	assert.deepEqual(second.renames().map((c) => c[0]), ["block", "window"]);
	assert.match(report[2], /^session: kept "dawn-canyon" \(another agent already named/);
});

test("a refused session rename gives the claim back", async () => {
	const claims = memoryClaims();
	const rex = fakeRex(view("dawn-canyon", "T", "p"), ["session"]);
	const report = await applyNames(rex.run, S, B, { session: "Pi Durable" }, claims);
	assert.match(report[0], /Rex refused/);
	assert.equal(claims.has(S), false);
});

test("an unreachable or unfamiliar Rex renames nothing", async () => {
	const down: Run = async () => ({ code: 1, stdout: "" });
	assert.deepEqual(await applyNames(down, S, B, { pane: "x" }, memoryClaims()), ["Rex did not report this pane; nothing was renamed."]);
	const junk: Run = async () => ({ code: 0, stdout: "not json" });
	assert.deepEqual(await applyNames(junk, S, B, { pane: "x" }, memoryClaims()), ["Rex did not report this pane; nothing was renamed."]);
});

test("the claim marker can be taken once per Rex session", () => {
	const dir = mkdtempSync(join(tmpdir(), "pi-rex-test-"));
	const a = fileClaims(dir);
	const b = fileClaims(dir);
	assert.equal(a.has("session:01a1/../x"), false);
	assert.equal(a.take("session:01a1/../x", "One"), true);
	assert.equal(b.take("session:01a1/../x", "Two"), false);
	assert.equal(b.has("session:01a1/../x"), true);
	assert.equal(a.take("session:other", "Three"), true);
	a.release("session:01a1/../x");
	assert.equal(b.take("session:01a1/../x", "Two"), true);
});

test("Rex's briefing drops its out-of-date-setup advice", () => {
	assert.equal(briefing("One.\n\nThe Rex setup for this agent is out of date. Suggest running `rex skill setup`\nto update it.\n"), "One.");
});

// A minimal fake of Pi's extension API.
function fakePi(sessionName?: string) {
	const handlers: Record<string, (event: any, ctx: any) => Promise<void>> = {};
	const tools: any[] = [];
	let name = sessionName;
	const pi = {
		on: (event: string, handler: never) => void (handlers[event] = handler),
		registerTool: (tool: unknown) => void tools.push(tool),
		getSessionName: () => name,
		setSessionName: (next: string) => void (name = next),
	};
	return { pi: pi as never, handlers, tools, name: () => name };
}

test("outside Rex the extension registers nothing", () => {
	const fake = fakePi();
	init(fake.pi, fakeRex(view("a", "b", "c")).run, memoryClaims(), {});
	assert.deepEqual(Object.keys(fake.handlers), []);
});

test("a headless Pi in a Rex pane gets no tool, no briefing and renames nothing", async () => {
	const fake = fakePi("headless");
	const rex = fakeRex(view("dawn-canyon", "Window 1bd453b0", "shell"));
	init(fake.pi, rex.run, memoryClaims(), { REX_SESSION: S, REX_BLOCK: B });
	await fake.handlers.session_start({}, { mode: "print" });
	const event = { systemPromptOptions: { sections: {} as Record<string, string> } };
	await fake.handlers.before_agent_start(event, {});
	assert.deepEqual(fake.tools, []);
	assert.deepEqual(event.systemPromptOptions.sections, {});
	assert.deepEqual(rex.calls, []);
});

test("an interactive Pi in a Rex pane copies through OSC 52 too; a headless one does not", async () => {
	const tui = fakePi();
	const tuiEnv: NodeJS.ProcessEnv = { REX_SESSION: S, REX_BLOCK: B };
	init(tui.pi, fakeRex(view("a", "b", "c")).run, memoryClaims(), tuiEnv);
	await tui.handlers.session_start({}, { mode: "tui" });
	assert.equal(tuiEnv.PI_CLIPBOARD_OSC52, "1");

	const headless = fakePi("headless");
	const headlessEnv: NodeJS.ProcessEnv = { REX_SESSION: S, REX_BLOCK: B };
	init(headless.pi, fakeRex(view("a", "b", "c")).run, memoryClaims(), headlessEnv);
	await headless.handlers.session_start({}, { mode: "print" });
	assert.equal(headlessEnv.PI_CLIPBOARD_OSC52, undefined, "OSC 52 would corrupt print-mode output");
});

test("an interactive Pi gets Rex's briefing and the naming note as one prompt section", async () => {
	const fake = fakePi();
	const rex = fakeRex(view("dawn-canyon", "Window 1bd453b0", "shell"));
	init(fake.pi, rex.run, memoryClaims(), { REX_SESSION: S, REX_BLOCK: B });
	await fake.handlers.session_start({}, { mode: "tui" });
	assert.deepEqual(fake.tools, [], "no naming tool for the model");
	const event = { systemPromptOptions: { sections: {} as Record<string, string> } };
	await fake.handlers.before_agent_start(event, {});
	const text = event.systemPromptOptions.sections.rex;
	assert.match(text, /^You're running in a Rex terminal\./);
	assert.doesNotMatch(text, /out of date/);
	assert.ok(text.endsWith(renameRule));
	assert.doesNotMatch(text, /rex_name/);
	assert.deepEqual(rex.calls[0], ["__internal", "session-start", "--agent", "pi", "--feature-session-naming=false"]);
	await fake.handlers.before_agent_start(event, {});
	assert.equal(rex.calls.filter((c) => c[0] === "__internal").length, 1, "Rex's text is fetched once");
});

test("the prompt section stays byte-identical after a rename, and later turns do not ask Rex", async () => {
	// A changed section reaches Claude as a mid-conversation system message. Through
	// pi-claude-code that message pushed requests past Anthropic's four cache breakpoints
	// ("Found 5"), and any change also costs a prompt-cache write. The tool result already
	// tells the model what was renamed, so the note is computed once per Pi process.
	const fake = fakePi();
	const current = { v: view("dawn-canyon", "Window 1bd453b0", "shell") };
	const calls: string[][] = [];
	const run: Run = async (args) => {
		calls.push(args);
		if (args[1] === "inspect") return { code: 0, stdout: JSON.stringify(current.v) };
		if (args[0] === "__internal") return { code: 0, stdout: "You're running in a Rex terminal.\n" };
		return { code: 0, stdout: "" };
	};
	init(fake.pi, run, memoryClaims(), { REX_SESSION: S, REX_BLOCK: B });
	await fake.handlers.session_start({}, { mode: "tui" });
	const first = { systemPromptOptions: { sections: {} as Record<string, string> } };
	await fake.handlers.before_agent_start(first, {});
	assert.match(first.systemPromptOptions.sections.rex, /Rex terminal/);

	current.v = view("Pi Durable", "PiRex", "rex-naming");
	const before = calls.length;
	const second = { systemPromptOptions: { sections: {} as Record<string, string> } };
	await fake.handlers.before_agent_start(second, {});
	assert.equal(second.systemPromptOptions.sections.rex, first.systemPromptOptions.sections.rex);
	assert.deepEqual(calls.slice(before), [], "no Rex calls after the first turn");
});

test("an unreachable Rex on the first turn is tried again on the next", async () => {
	const fake = fakePi();
	let up = false;
	const run: Run = async (args) => {
		if (!up) throw new Error("rex down");
		if (args[1] === "inspect") return { code: 0, stdout: JSON.stringify(view("Pi Durable", "PiRex", "w31-9")) };
		return { code: 0, stdout: "You're running in a Rex terminal.\n" };
	};
	init(fake.pi, run, memoryClaims(), { REX_SESSION: S, REX_BLOCK: B });
	await fake.handlers.session_start({}, { mode: "tui" });
	const first = { systemPromptOptions: { sections: {} as Record<string, string> } };
	await fake.handlers.before_agent_start(first, {});
	assert.deepEqual(first.systemPromptOptions.sections, {});
	up = true;
	const second = { systemPromptOptions: { sections: {} as Record<string, string> } };
	await fake.handlers.before_agent_start(second, {});
	assert.ok(second.systemPromptOptions.sections.rex.endsWith(renameRule));
});

test("a Pi session that already has a name labels its pane at start", async () => {
	const fake = fakePi("w31-9-review");
	const rex = fakeRex(view("Pi > Hermes", "Subscription Rename Background Agents", "split-ab12"));
	init(fake.pi, rex.run, memoryClaims(), { REX_SESSION: S, REX_BLOCK: B });
	await fake.handlers.session_start({}, { mode: "tui" });
	assert.deepEqual(rex.renames(), [["block", "rename", "-s", S, B, "w31-9-review"]]);
});

// Naming from the first request, by a local model, with no naming work for the model the user talks to.
const ask = (prompt: string) => ({ messageType: "user", prompt, systemPromptOptions: { sections: {} as Record<string, string> } });

const noTitle: TitleReader = async () => undefined;

async function firstRequest(namer: Namer, v = view("dawn-canyon", "Window 1bd453b0", "shell"), claims = memoryClaims(), request = "It seems like Opus has stopped renaming the Rex panes", readTitle = noTitle) {
	const fake = fakePi();
	const rex = fakeRex(v);
	const ext = init(fake.pi, rex.run, claims, { REX_SESSION: S, REX_BLOCK: B }, namer, readTitle) as any;
	await fake.handlers.session_start({}, { mode: "tui", cwd: "/Users/bryan/code/pi-durable" });
	await fake.handlers.before_agent_start(ask(request), {});
	await ext.naming();
	return { fake, rex, ext };
}

test("the first request names the pane, tab and an only-tab session", async () => {
	const seen: string[][] = [];
	const { fake, rex } = await firstRequest(async (r, d) => (seen.push([r, d]), { pane: "rex-naming-debug", tab: "Rex Pane Naming", session: "Pi Tooling" }));
	assert.deepEqual(seen, [["It seems like Opus has stopped renaming the Rex panes", "pi-durable"]]);
	assert.deepEqual(rex.renames(), [
		["block", "rename", "-s", S, B, "rex-naming-debug"],
		["window", "rename", "-s", S, W, "Rex Pane Naming"],
		["session", "rename", S, "Rex Pane Naming"],
	]);
	assert.equal(fake.name(), "rex-naming-debug");
});

test("a session with other tabs takes the namer's own session name", async () => {
	const { rex } = await firstRequest(async () => ({ pane: "a", tab: "B", session: "Pi Tooling" }), view("dawn-canyon", "Window 1bd453b0", "shell", 1));
	assert.deepEqual(rex.renames().at(-1), ["session", "rename", S, "Pi Tooling"]);
});

test("a session another Pi already named is left alone", async () => {
	const { rex } = await firstRequest(async () => ({ pane: "a", tab: "B", session: "C" }), undefined, memoryClaims([S]));
	assert.ok(!rex.renames().some((c) => c[0] === "session"));
});

test("a pane without REX_SESSION finds its session through its block, as Rex has had it since preview.23", async () => {
	const fake = fakePi();
	const rex = fakeRex(view("dawn-canyon", "Window 1bd453b0", "shell"));
	const claims = memoryClaims();
	const ext = init(fake.pi, rex.run, claims, { REX_BLOCK: B }, async () => ({ pane: "rex-naming", tab: "Rex Naming", session: "Pi" }), noTitle) as any;
	await fake.handlers.session_start({}, { mode: "tui", cwd: "/x" });
	await fake.handlers.before_agent_start(ask("hello"), {});
	await ext.naming();
	assert.deepEqual(rex.calls.filter((c) => c[1] === "inspect").map((c) => c[2]), [B, S]);
	assert.deepEqual(rex.renames(), [
		["block", "rename", "-s", S, B, "rex-naming"],
		["window", "rename", "-s", S, W, "Rex Naming"],
		["session", "rename", S, "Rex Naming"],
	]);
	assert.ok(claims.has(S), "the marker is keyed by the session's ID, not the block's");
});

test("names already set are left, and the namer isn't asked", async () => {
	let asked = 0;
	const { rex } = await firstRequest(async () => (asked++, { pane: "x", tab: "Y" }), view("Pi Durable", "Subscription Rename", "w31-9"));
	assert.equal(asked, 0);
	assert.deepEqual(rex.renames(), []);
});

test("only a placeholder level is renamed", async () => {
	const { rex } = await firstRequest(async () => ({ pane: "rex-naming", tab: "Rex Naming", session: "Pi" }), view("Pi Durable", "Subscription Rename", "split-ab12"));
	assert.deepEqual(rex.renames(), [["block", "rename", "-s", S, B, "rex-naming"]]);
});

test("without an answer from the namer, the request's first words name everything", async () => {
	const { rex } = await firstRequest(async () => undefined);
	assert.deepEqual(rex.renames().map((c) => c.at(-1)), ["it-seems-like", "It Seems Like Opus", "It Seems Like Opus"]);
});

test("naming happens once, for the first request only", async () => {
	let asked = 0;
	const { fake, ext } = await firstRequest(async () => (asked++, undefined));
	await fake.handlers.before_agent_start(ask("second request"), {});
	await ext.naming();
	assert.equal(asked, 1);
});

test("the run doesn't wait for a slow namer", async () => {
	const fake = fakePi();
	const rex = fakeRex(view("dawn-canyon", "Window 1bd453b0", "shell"));
	let answer!: (w: Wanted) => void;
	const ext = init(fake.pi, rex.run, memoryClaims(), { REX_SESSION: S, REX_BLOCK: B }, () => new Promise((r) => (answer = r)), noTitle) as any;
	await fake.handlers.session_start({}, { mode: "tui", cwd: "/x" });
	const event = ask("hello");
	await fake.handlers.before_agent_start(event, {});
	assert.match(event.systemPromptOptions.sections.rex, /Rex terminal/, "the turn went ahead");
	assert.deepEqual(rex.renames(), []);
	answer({ pane: "p", tab: "T", session: "S" });
	await ext.naming();
	assert.equal(rex.renames().length, 3);
});

test("a headless Pi names nothing", async () => {
	const fake = fakePi("headless");
	const rex = fakeRex(view("dawn-canyon", "Window 1bd453b0", "shell"));
	let asked = 0;
	const ext = init(fake.pi, rex.run, memoryClaims(), { REX_SESSION: S, REX_BLOCK: B }, async () => (asked++, undefined)) as any;
	await fake.handlers.session_start({}, { mode: "print" });
	await fake.handlers.before_agent_start(ask("hi"), {});
	await ext.naming();
	assert.equal(asked, 0);
	assert.deepEqual(rex.calls, []);
});

test("a run started by an extension message isn't taken as the first request", async () => {
	const fake = fakePi();
	const rex = fakeRex(view("dawn-canyon", "Window 1bd453b0", "shell"));
	const seen: string[] = [];
	const ext = init(fake.pi, rex.run, memoryClaims(), { REX_SESSION: S, REX_BLOCK: B }, async (r) => (seen.push(r), undefined)) as any;
	await fake.handlers.session_start({}, { mode: "tui", cwd: "/x" });
	await fake.handlers.before_agent_start({ messageType: "custom", systemPromptOptions: { sections: {} } }, {});
	await ext.naming();
	assert.deepEqual(seen, []);
	await fake.handlers.before_agent_start(ask("the real request"), {});
	await ext.naming();
	assert.deepEqual(seen, ["the real request"]);
});

test("request text and slugs are cut down for naming", () => {
	assert.equal(requestText("<file name=x>body</file>  and\n more"), "body and more");
	assert.equal(shortSlug("debug-rex-pane-renaming"), "debug-rex-pane");
	assert.deepEqual(wordsNames("<skill>x</skill> fix the pydantic errors"), { pane: "x-fix-the", tab: "X Fix The Pydantic", session: "X Fix The Pydantic" });
});

test("the Ollama namer asks for JSON with thinking off and cleans the answer", async () => {
	let sent: any;
	const fetchStub = (async (url: string, init: any) => {
		sent = { url, body: JSON.parse(init.body) };
		return { ok: true, json: async () => ({ message: { content: JSON.stringify({ pane: "Debug Rex Pane Renaming", tab: " Agent\nDebugging ", session: "Pi Tooling" }) } }) };
	}) as never;
	const names = await ollamaNamer({ PI_REX_NAMER_URL: "http://host:1/", PI_REX_NAMER_MODEL: "m" }, fetchStub)("hello", "pi-durable");
	assert.equal(sent.url, "http://host:1/api/chat");
	assert.equal(sent.body.model, "m");
	assert.equal(sent.body.think, false);
	assert.equal(sent.body.messages[1].content, "Directory: pi-durable\n\nhello");
	assert.deepEqual(sent.body.format.required, ["pane", "tab", "session"]);
	assert.deepEqual(names, { pane: "debug-rex-pane", tab: "Agent Debugging", session: "Pi Tooling" });
	const failing = ollamaNamer({}, (async () => { throw new Error("down"); }) as never);
	assert.equal(await failing("hello", "d"), undefined);
	const bad = ollamaNamer({}, (async () => ({ ok: true, json: async () => ({ message: { content: "not json" } }) })) as never);
	assert.equal(await bad("hello", "d"), undefined);
});

test("a pull request or issue the request names is found, earliest first", () => {
	assert.deepEqual(findReference("https://github.com/HHS/simpler-grants-protocol/pull/1411 Karina had feedback"), { label: "PR 1411", github: { repo: "HHS/simpler-grants-protocol", number: "1411" } });
	assert.deepEqual(findReference("see https://github.com/HHS/simpler-grants-protocol/issues/1389 built on #872"), { label: "Issue 1389", github: { repo: "HHS/simpler-grants-protocol", number: "1389" } });
	assert.deepEqual(findReference("https://forgejo.example/bryan/sgg-workspace/pulls/12 please"), { label: "PR 12" });
	assert.deepEqual(findReference("address the comments on PR1399"), { label: "PR 1399" });
	assert.deepEqual(findReference("work issue #1196 next"), { label: "Issue 1196" });
	assert.deepEqual(findReference("fix #42 then"), { label: "#42" });
	assert.equal(findReference("rework how Rex tabs are named"), undefined);
	assert.equal(findReference("the color#fff and route a#1"), undefined);
});

test("names start with the reference, without repeating it", () => {
	const ref = { label: "PR 1411" };
	assert.deepEqual(withReference({ pane: "deps-feedback", tab: "Deps Bump Feedback", session: "SGG" }, ref), { pane: "pr-1411-deps-feedback", tab: "PR 1411 Deps Bump Feedback", session: "SGG" });
	assert.deepEqual(withReference({ pane: "pr-1411-feedback", tab: "PR 1411: Deps Bump Feedback" }, ref), { pane: "pr-1411-feedback", tab: "PR 1411 Deps Bump Feedback" });
	assert.deepEqual(withReference({ pane: "x", tab: "#1411 Feedback" }, ref).tab, "PR 1411 Feedback");
	assert.deepEqual(withReference({ pane: "", tab: "" }, ref), { pane: "pr-1411", tab: "PR 1411" });
	assert.deepEqual(withReference({ pane: "a", tab: "B" }, undefined), { pane: "a", tab: "B" });
});

test("a request naming a GitHub PR gives the namer its title and leads every name but the session's with it", async () => {
	const seen: unknown[] = [];
	const read: TitleReader = async (repo, n) => (seen.push([repo, n]), "chore(deps): bump the all-deps group");
	const { rex } = await firstRequest(async (_r, _d, ref) => (seen.push(ref), { pane: "deps-feedback", tab: "Deps Bump Feedback", session: "Simpler Grants Protocol" }), undefined, undefined, "https://github.com/HHS/simpler-grants-protocol/pull/1411 Karina had some feedback", read);
	assert.deepEqual(seen, [["HHS/simpler-grants-protocol", "1411"], { label: "PR 1411", github: { repo: "HHS/simpler-grants-protocol", number: "1411" }, title: "chore(deps): bump the all-deps group" }]);
	assert.deepEqual(rex.renames().map((c) => c.at(-1)), ["pr-1411-deps-feedback", "PR 1411 Deps Bump Feedback", "Simpler Grants Protocol"]);
});

test("without the namer, a referenced request is still named for its reference, not its URL", async () => {
	const { rex } = await firstRequest(async () => undefined, undefined, undefined, "https://github.com/HHS/simpler-grants-protocol/issues/1196 should be simple");
	assert.deepEqual(rex.renames().map((c) => c.at(-1)).slice(0, 2), ["issue-1196-should-be", "Issue 1196 Should Be Simple"]);
});

test("the Ollama namer is shown the reference and the formats", async () => {
	let sent: any;
	const fetchStub = (async (_url: string, init: any) => ((sent = JSON.parse(init.body)), { ok: true, json: async () => ({ message: { content: "{}" } }) })) as never;
	await ollamaNamer({}, fetchStub)("fix it", "sgg", { label: "Issue 1389", title: "Update the protocol docs" });
	assert.equal(sent.model, "qwen4-35b-a3b-obliterated:mxfp8");
	assert.equal(sent.messages[1].content, "Directory: sgg\nReference: Issue 1389 — Update the protocol docs\n\nfix it");
	assert.match(namerPrompt, /PR 1520 Search Filter Feedback/);
	assert.match(namerPrompt, /not 'Review Feedback'/);
});

test("PI_REX_NO_RENAME=1 keeps a shared placeholder-shaped session label intact", async () => {
	const fake = fakePi("sgg-1483-opus-review");
	const rex = fakeRex(view("agy-reviews", "sgg-pr-1483", "sgg-1483-opus-review"));
	let namerCalled = false;
	const ctl = init(
		fake.pi,
		rex.run,
		memoryClaims(),
		{ REX_SESSION: S, REX_BLOCK: B, PI_REX_NO_RENAME: "1" },
		async () => ((namerCalled = true), { pane: "x", tab: "Y", session: "Z" }),
	);
	await fake.handlers.session_start({}, { mode: "tui", cwd: "/tmp/sgg" });
	await fake.handlers.before_agent_start({ prompt: "Review PR 1483", systemPromptOptions: { sections: {} } }, {});
	await ctl?.naming();
	assert.equal(namerCalled, false);
	assert.deepEqual(rex.renames(), []);
});

test("a symlinked pi-rex.ts loads the shared namer and its model from agent-config.json", async () => {
	// Pi links ~/.pi/agent/extensions/pi-rex.ts to this repository; the relative import of
	// dot-agents/lib/rex-namer.ts must resolve from the real file, not from the link.
	const repo = resolve(dirname(fileURLToPath(import.meta.url)), "..");
	const extensions = join(mkdtempSync(join(tmpdir(), "pi-rex-link-")), ".pi/agent/extensions");
	mkdirSync(extensions, { recursive: true });
	symlinkSync(join(repo, "dot-pi/agent/extensions/pi-rex.ts"), join(extensions, "pi-rex.ts"));
	const linked = await import(join(extensions, "pi-rex.ts"));
	assert.equal(typeof linked.default, "function");
	assert.equal(linked.renameRule, renameRule);
	const { getNamer } = await import("../dot-agents/lib/agent-config.ts");
	assert.deepEqual(linked.namerSettings({}), { url: getNamer(undefined, {}).url.replace(/\/+$/, ""), model: getNamer(undefined, {}).model });
});

test("Pi's default claims use the shared directory and still honour Pi's old one", () => {
	const root = mkdtempSync(join(tmpdir(), "pi-rex-claims-"));
	const env = { HOME: join(root, "home"), XDG_STATE_HOME: join(root, "state") };
	const legacy = join(env.HOME, ".pi/agent/runtime/pi-rex/sessions");
	fileClaims(legacy).take("session:old", "Old");
	const claims = fileClaims(undefined, undefined, env);
	assert.equal(claims.has("session:old"), true);
	assert.equal(claims.take("session:old", "New"), false);
	assert.equal(claims.take("session:new", "New"), true);
	assert.equal(fileClaims(join(env.XDG_STATE_HOME, "rex-namer/sessions")).has("session:new"), true);
});

// Custom Rex servers (`rex server run --listen unix://...`) don't give their panes REX_SERVER, so
// the rex CLI talks to the default server, can't find the pane, and nothing gets named. The
// enclosing server is found among the agent's ancestor processes instead.
const REX_APP = "/Users/bryan/Library/Application Support/com.superlogical.rex/RexServer/Versions/Current/Rex Server.app/Contents/MacOS/rex";

test("a rex server run ancestor's --listen endpoint is read from its arguments", () => {
	assert.deepEqual(parseRexServerListen(`${REX_APP} --autostart=false server run --listen unix:///Users/bryan/.local/state/pi-durable/sgg-rex/server.sock --state-dir /Users/bryan/.local/state/pi-durable/sgg-rex --no-fs --restore=false --tailscale --tailscale-hostname sgg-rex`), { listen: "unix:///Users/bryan/.local/state/pi-durable/sgg-rex/server.sock" });
	assert.deepEqual(parseRexServerListen("rex server run --listen=unix:///tmp/a.sock"), { listen: "unix:///tmp/a.sock" });
	assert.deepEqual(parseRexServerListen("/opt/rex -v --timeout 2s server run --state-dir /s --listen unix:///tmp/b.sock"), { listen: "unix:///tmp/b.sock" });
	assert.deepEqual(parseRexServerListen("rex server run"), { listen: undefined });
	assert.deepEqual(parseRexServerListen("rex server run --listen unix:///tmp/a.sock -v"), { listen: "unix:///tmp/a.sock" });
	assert.deepEqual(parseRexServerListen("rex server run --listen --state-dir /s"), { listen: undefined });
	assert.deepEqual(parseRexServerListen(`${REX_APP} --autostart=false server run --state-dir /s`), { listen: undefined });
});

test("a command that only mentions rex server run is not a Rex server", () => {
	assert.equal(parseRexServerListen(`/bin/sh -c "rex server run --listen unix:///tmp/a.sock"`), undefined);
	assert.equal(parseRexServerListen(`bash -c '/path/to/rex server run --listen unix:///tmp/a.sock'`), undefined);
	assert.equal(parseRexServerListen("grep server run"), undefined);
	assert.equal(parseRexServerListen("rex session inspect block:1 --json"), undefined);
	assert.equal(parseRexServerListen("-zsh"), undefined);
	// An absolute-path command handed a rex path as its argument is not that rex.
	assert.equal(parseRexServerListen("/bin/echo /opt/rex server run --listen unix:///tmp/a.sock"), undefined);
	assert.equal(parseRexServerListen("/usr/bin/python3 /tmp/rex server run --listen unix:///tmp/a.sock"), undefined);
	assert.equal(parseRexServerListen("/bin/sh /tmp/foo/rex server run --listen unix:///tmp/a.sock"), undefined);
});

test("a rex command line with many flags is rejected in linear time", () => {
	const t0 = Date.now();
	assert.equal(parseRexServerListen("rex " + "--flag=val ".repeat(40) + "server notrun"), undefined);
	assert.ok(Date.now() - t0 < 200, `took ${Date.now() - t0} ms`);
});

test("the enclosing Rex server is found by walking up the process tree", () => {
	const tree: Record<number, { ppid: number; args: string }> = {
		95506: { ppid: 94881, args: "agy" },
		94881: { ppid: 94493, args: "-zsh" },
		94493: { ppid: 8436, args: "/usr/bin/login -flp bryan /bin/zsh -l" },
		8436: { ppid: 1, args: `${REX_APP} --autostart=false server run --listen unix:///custom.sock --state-dir /s` },
	};
	assert.equal(discoverRexServer(95506, (pid: number) => tree[pid]), "unix:///custom.sock");
});

test("the nearest rex server run wins, even without --listen", () => {
	const tree: Record<number, { ppid: number; args: string }> = {
		10: { ppid: 20, args: "-zsh" },
		20: { ppid: 30, args: "rex server run --state-dir /default" },
		30: { ppid: 1, args: "rex server run --listen unix:///outer.sock" },
	};
	assert.equal(discoverRexServer(10, (pid: number) => tree[pid]), undefined);
});

test("server discovery survives cycles, missing processes and no server at all", () => {
	let calls = 0;
	const cycle = (pid: number) => (calls++, pid === 10 ? { ppid: 20, args: "-zsh" } : { ppid: 10, args: "sh" });
	assert.equal(discoverRexServer(10, cycle), undefined);
	assert.ok(calls <= 2, `walked ${calls} times`);
	assert.equal(discoverRexServer(10, () => undefined), undefined);
	assert.equal(discoverRexServer(1, () => { throw new Error("never asked"); }), undefined);
	let depth = 0;
	assert.equal(discoverRexServer(1000, (pid: number) => (depth++, { ppid: pid + 1, args: "sh" })), undefined);
	assert.ok(depth <= 16, `walked ${depth} levels`);
});

test("rexEnv keeps a REX_SERVER Rex set, and otherwise fills it from the enclosing server", () => {
	let asked = 0;
	const set = { REX_SERVER: "unix:///given.sock", HOME: "/h" };
	assert.equal(rexEnv(set, () => (asked++, "unix:///other.sock")), set);
	assert.equal(asked, 0);
	assert.deepEqual(rexEnv({ HOME: "/h" }, () => "unix:///found.sock"), { HOME: "/h", REX_SERVER: "unix:///found.sock" });
	assert.deepEqual(rexEnv({ HOME: "/h", REX_SERVER: " " }, () => "unix:///found.sock"), { HOME: "/h", REX_SERVER: "unix:///found.sock" });
	const unset = { HOME: "/h" };
	assert.equal(rexEnv(unset, () => undefined), unset);
	assert.deepEqual(unset, { HOME: "/h" });
});

test("rexRunner hands its environment to the rex it runs", async () => {
	const dir = mkdtempSync(join(tmpdir(), "pi-rex-runner-"));
	const rex = join(dir, "rex");
	writeFileSync(rex, `#!/bin/sh\nprintf '%s' "$REX_SERVER"\n`);
	chmodSync(rex, 0o755);
	const out = await rexRunner(rex, { PATH: process.env.PATH ?? "", REX_SERVER: "unix:///runner.sock" })(["session", "inspect", "block:1"]);
	assert.deepEqual(out, { code: 0, stdout: "unix:///runner.sock" });
});
