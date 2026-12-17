// Rex pane, tab and session naming shared by every harness that runs in a Rex pane: Pi's
// extension (dot-pi/agent/extensions/pi-rex.ts) and the Antigravity CLI's hook
// (dot-agents/hooks/agy-rex-hook.ts). From a first request it names whatever still carries a
// placeholder: a local Ollama model (agent-config.json's namer role) proposes the names, the
// request's first words stand in without it, and a pull request or issue the request names leads
// the pane and tab names. A session is named once: the first agent to name it leaves a claim
// marker under ~/.local/state/rex-namer/sessions/ (Pi's older ~/.pi/agent/runtime/pi-rex/sessions/
// is still read), and no agent of any harness names that session again.
//
// Run directly, it names one pane in the foreground, for a hook that starts it detached:
//   node rex-namer.ts name --block <REX_BLOCK> [--session <ref>] [--directory <name>] --request <text>
import { execFile, execFileSync } from "node:child_process";
import { existsSync, mkdirSync, realpathSync, rmSync, writeFileSync } from "node:fs";
import { homedir } from "node:os";
import { join } from "node:path";
import { fileURLToPath } from "node:url";
import { getNamer } from "./agent-config.ts";

export type Run = (args: string[]) => Promise<{ code: number; stdout: string }>;

export interface Location {
	/** The session's own ID, as Rex reports it: the key for the naming marker. */
	sessionId: string;
	session: string;
	windowId: string;
	tab: string;
	pane: string;
	tabs: number;
}

export interface Claims {
	has(sessionId: string): boolean;
	/** True when this call created the marker, so exactly one caller wins. */
	take(sessionId: string, label: string): boolean;
	release(sessionId: string): void;
}

export function rexCommand(env: NodeJS.ProcessEnv = process.env): string {
	// Rex's CLI is not on PATH in every pane; Rex exports its directory instead.
	return env.REX_BIN_DIR ? join(env.REX_BIN_DIR, "rex") : "rex";
}

/** A process's parent PID and full command line; undefined when it can't be read. */
export type ProcessLookup = (pid: number) => { ppid: number; args: string } | undefined;

export const psProcess: ProcessLookup = (pid) => {
	try {
		const out = execFileSync("ps", ["-ww", "-o", "ppid=,args=", "-p", String(pid)], { encoding: "utf8", timeout: 2000 });
		const m = /^\s*(\d+)\s+(.*?)\s*$/.exec(out.split("\n").find((l) => l.trim()) ?? "");
		return m ? { ppid: Number(m[1]), args: m[2] } : undefined;
	} catch {
		return undefined;
	}
};

// A `rex [global flags] server run ...` command line. The executable is `rex`, bare or at an
// absolute path that may hold spaces (`.../Rex Server.app/Contents/MacOS/rex`) but no quote, no
// ` -` flag and no ` /` argument, so a shell, grep or other command that merely mentions
// `rex server run` in its arguments never matches.
const rexServerRun = /^(?:\/(?:[^'"\s]|\s(?![-/]))*\/)?rex(?:\s+-{1,2}\w[\w-]*(?:=\S*)?(?:\s+(?!-)(?!server\b)\S+)?)*\s+server\s+run(?:\s+(.*))?$/;

/**
 * Whether a command line is a Rex server (`rex ... server run ...`), and if so the endpoint its
 * `--listen` flag names (`listen` undefined when it has none). Undefined for any other command.
 */
export function parseRexServerListen(args: string): { listen?: string } | undefined {
	const m = rexServerRun.exec(args.trim());
	if (!m) return undefined;
	const flag = /(?:^|\s)--listen(?:=|\s+)((?!-).*?)(?=\s+-|$)/.exec(m[1] ?? "");
	return { listen: flag?.[1].trim() || undefined };
}

/**
 * The endpoint of the Rex server this process runs under, from the nearest `rex server run`
 * ancestor's `--listen`. A custom server (`rex server run --listen unix://...`) doesn't give its
 * panes REX_SERVER, so without this the rex CLI asks the default server about a pane it doesn't
 * hold. Undefined when the nearest server has no `--listen` (it is the default one) or none is found.
 */
export function discoverRexServer(startPid: number = process.ppid, lookup: ProcessLookup = psProcess): string | undefined {
	const seen = new Set<number>();
	let pid = startPid;
	for (let depth = 0; pid > 1 && depth < 16 && !seen.has(pid); depth++) {
		seen.add(pid);
		const info = lookup(pid);
		if (!info) return undefined;
		const server = parseRexServerListen(info.args);
		if (server) return server.listen;
		pid = info.ppid;
	}
	return undefined;
}

/** `env` with REX_SERVER filled from the enclosing Rex server when Rex didn't set it. */
export function rexEnv(env: NodeJS.ProcessEnv = process.env, discover: () => string | undefined = () => discoverRexServer()): NodeJS.ProcessEnv {
	if (env.REX_SERVER?.trim()) return env;
	const server = discover()?.trim();
	return server ? { ...env, REX_SERVER: server } : env;
}

export const placeholder = {
	// Rex generates two lowercase words, such as `dawn-canyon`. A hand-set label of the
	// same shape is indistinguishable; the names this extension writes never have it.
	session: (label: string) => /^[a-z]+-[a-z]+$/.test(label),
	tab: (label: string) => /^Window [0-9a-f]{8}$/.test(label),
	pane: (label: string) => label === "shell" || /^(split|fork)-[0-9a-f]{4}$/.test(label),
};

export function slug(text: string): string {
	return text.toLowerCase().replace(/[^a-z0-9]+/g, "-").replace(/^-+|-+$/g, "").slice(0, 32).replace(/-+$/, "");
}

export function title(text: string): string {
	// A leading dash would read as a flag to the rex CLI.
	return text.replace(/[\u0000-\u001f\u007f-\u009f]/g, " ").replace(/\s+/g, " ").trim().replace(/^-+\s*/, "").slice(0, 40).trim();
}

/** Find a pane in `rex session inspect --json` output. */
export function locate(view: any, blockId: string): Location | undefined {
	for (const window of view?.windows ?? []) {
		for (const layer of window.layers ?? []) {
			for (const block of layer.blocks ?? []) {
				if (block.block_id !== blockId) continue;
				return {
					sessionId: String(view.session_id ?? ""),
					session: String(view.label ?? ""),
					windowId: String(window.window_id),
					tab: String(window.label ?? ""),
					pane: String(block.label ?? ""),
					tabs: view.windows.length,
				};
			}
		}
	}
	return undefined;
}

/** Rex's own briefing for agents, minus its advice about a setup this extension replaces. */
export function briefing(text: string): string {
	return text.split(/\n{2,}/).filter((p) => p.trim() && !/^The Rex setup for this agent is out of date/.test(p.trim())).join("\n\n").trim();
}

/** Appended to Rex's briefing: the names are this extension's to give, not the model's. */
export const renameRule = "Don't rename the Rex session, tabs or panes with the rex CLI unless the user asks.";

export interface Wanted {
	pane?: string;
	tab?: string;
	session?: string;
}

/**
 * Rename whatever still has a placeholder. Returns one report line per requested level.
 * `session` is the session's ID or, as Rex accepts since 0.1.0-preview.23, the pane's block ID.
 */
export async function applyNames(run: Run, session: string, blockId: string, want: Wanted, claims: Claims): Promise<string[]> {
	const inspected = await run(["session", "inspect", session, "--json"]);
	let loc: Location | undefined;
	try {
		loc = inspected.code === 0 ? locate(JSON.parse(inspected.stdout), blockId) : undefined;
	} catch {
		loc = undefined;
	}
	if (!loc) return ["Rex did not report this pane; nothing was renamed."];
	// The session's own ID, so the naming marker is shared by every pane of the session.
	const sessionId = loc.sessionId || session;

	const report: string[] = [];
	const rename = async (level: string, current: string, next: string, free: boolean, args: string[], why: string) => {
		if (!next) return void report.push(`${level}: no usable name given`);
		if (!free) return void report.push(`${level}: kept "${current}" (${why})`);
		const result = await run([...args, next]);
		report.push(result.code === 0 ? `${level}: renamed to "${next}"` : `${level}: Rex refused the rename, still "${current}"`);
		return result.code === 0;
	};

	if (want.pane !== undefined) {
		await rename("pane", loc.pane, slug(want.pane), placeholder.pane(loc.pane), ["block", "rename", "-s", sessionId, blockId], "already named");
	}
	if (want.tab !== undefined) {
		await rename("tab", loc.tab, title(want.tab), placeholder.tab(loc.tab), ["window", "rename", "-s", sessionId, loc.windowId], "already named");
	}
	if (want.session !== undefined) {
		const next = title(want.session);
		if (!placeholder.session(loc.session)) {
			report.push(`session: kept "${loc.session}" (already named)`);
		} else if (!next) {
			report.push("session: no usable name given");
		} else if (!claims.take(sessionId, next)) {
			report.push(`session: kept "${loc.session}" (another agent already named this session once)`);
		} else if (!(await rename("session", loc.session, next, true, ["session", "rename", sessionId], ""))) {
			claims.release(sessionId);
		}
	}
	return report;
}

/** Where claim markers go: one shared directory for every harness that names Rex sessions. */
export function claimsDir(env: NodeJS.ProcessEnv = process.env): string {
	return join(env.XDG_STATE_HOME || join(env.HOME || homedir(), ".local/state"), "rex-namer/sessions");
}

/** Where Pi kept its claim markers before the naming moved here; still read so no session is named twice. */
export function legacyClaimsDir(env: NodeJS.ProcessEnv = process.env): string {
	return join(env.HOME || homedir(), ".pi/agent/runtime/pi-rex/sessions");
}

/**
 * Claim markers in `dir`, also honouring markers in the `legacy` directories. Called without a
 * directory it uses the shared one and Pi's old one; given a directory, only that one unless
 * `legacy` names more.
 */
export function fileClaims(dir?: string, legacy?: string[], env: NodeJS.ProcessEnv = process.env): Claims {
	const primary = dir ?? claimsDir(env);
	const older = legacy ?? (dir === undefined ? [legacyClaimsDir(env)] : []);
	const name = (sessionId: string) => `${sessionId.replace(/[^\w.-]/g, "_")}.json`;
	const file = (sessionId: string) => join(primary, name(sessionId));
	const has = (sessionId: string) => [primary, ...older].some((d) => existsSync(join(d, name(sessionId))));
	return {
		has,
		take(sessionId, label) {
			if (older.some((d) => existsSync(join(d, name(sessionId))))) return false;
			try {
				mkdirSync(primary, { recursive: true, mode: 0o700 });
				// "wx" fails if the marker exists, so two agents cannot both take it.
				writeFileSync(file(sessionId), JSON.stringify({ label, pid: process.pid, at: new Date().toISOString() }), { flag: "wx", mode: 0o600 });
				return true;
			} catch {
				return false;
			}
		},
		release: (sessionId) => rmSync(file(sessionId), { force: true }),
	};
}

export function rexRunner(command: string, env?: NodeJS.ProcessEnv): Run {
	// Never start a server, and never let a hung one stall Pi.
	return (args) =>
		new Promise((done) =>
			execFile(command, ["--autostart=false", "--timeout", "2s", ...args], { timeout: 2500, maxBuffer: 4 * 1024 * 1024, ...(env ? { env } : {}) }, (err, stdout) =>
				done({ code: err ? 1 : 0, stdout: String(stdout ?? "") })),
		);
}

/** The pull request or issue a request is about, when it names one. */
export interface Reference {
	/** How names start: "PR 1411", "Issue 1389", or "#123" when the kind is unknown. */
	label: string;
	/** Where its title can be read: GitHub's `owner/repo` and number. */
	github?: { repo: string; number: string };
	/** Its title, when it could be read. */
	title?: string;
}

// What a reference looks like in a request, earliest match first: a GitHub or Forgejo URL,
// "PR 1411" / "PR1411" / "pull request #12", "issue 1196", or a bare "#123".
const referencePatterns: [RegExp, (m: RegExpExecArray) => Reference][] = [
	[/https?:\/\/([^/\s]+)\/([\w.-]+\/[\w.-]+)\/(pull|pulls|issues)\/(\d+)/i, (m) => ({
		label: `${/^pull/i.test(m[3]) ? "PR" : "Issue"} ${m[4]}`,
		...(m[1].toLowerCase() === "github.com" ? { github: { repo: m[2], number: m[4] } } : {}),
	})],
	[/\b(?:PR|pull request)\s*#?(\d+)\b/i, (m) => ({ label: `PR ${m[1]}` })],
	[/\bissue\s*#?(\d+)\b/i, (m) => ({ label: `Issue ${m[1]}` })],
	[/(?:^|[\s(])#(\d+)\b/, (m) => ({ label: `#${m[1]}` })],
];

/** The first pull request or issue the request names, if any. */
export function findReference(request: string): Reference | undefined {
	let best: { at: number; ref: Reference } | undefined;
	for (const [pattern, make] of referencePatterns) {
		const m = pattern.exec(request);
		if (m && (!best || m.index < best.at)) best = { at: m.index, ref: make(m) };
	}
	return best?.ref;
}

/** Reads a GitHub issue or pull request title with `gh`; undefined when it can't. */
export type TitleReader = (repo: string, number: string) => Promise<string | undefined>;

export function ghTitle(command = "gh"): TitleReader {
	return (repo, number) =>
		new Promise((done) =>
			execFile(command, ["api", `repos/${repo}/issues/${number}`, "--jq", ".title"], { timeout: 5000 }, (err, stdout) =>
				done(err ? undefined : String(stdout ?? "").trim().slice(0, 200) || undefined)),
		);
}

/** Start each name with the reference: "PR 1411 Deps Bump Feedback", "pr-1411-feedback". */
export function withReference(want: Wanted, ref: Reference | undefined): Wanted {
	if (!ref) return want;
	const prefix = slug(ref.label);
	const strip = (text: string, pattern: RegExp) => text.replace(pattern, "").trim();
	const num = ref.label.replace(/\D/g, "");
	const rest = strip(want.tab ?? "", new RegExp(`^(?:(?:PR|Issue|Pull Request)\\s*)?#?${num}\\b[\\s:·-]*`, "i"));
	const paneRest = slug(want.pane ?? "").split("-").filter((w) => w && w !== num && w !== "pr" && w !== "issue").slice(0, 2).join("-");
	return {
		...want,
		tab: title(rest ? `${ref.label} ${rest}` : ref.label),
		pane: slug(paneRest ? `${prefix}-${paneRest}` : prefix),
	};
}

/** Proposes names for a first request made in the named directory; undefined when it can't. */
export type Namer = (request: string, directory: string, ref?: Reference) => Promise<Wanted | undefined>;

/** Strip pasted markup and keep a request short enough for a naming prompt. */
export function requestText(request: string): string {
	return request.replace(/<[^>]*>/g, " ").replace(/\s+/g, " ").trim().slice(0, 2000);
}

/** A pane slug of at most three words. */
export function shortSlug(text: string): string {
	return slug(slug(text).split("-").filter(Boolean).slice(0, 3).join("-"));
}

/** Names from the request's own first words, for when no model answers. */
export function wordsNames(request: string): Wanted {
	const words = requestText(request).replace(/https?:\/\/\S+/g, " ").split(" ").filter((w) => /[a-z0-9]/i.test(w)).slice(0, 4).join(" ");
	const tab = title(words.replace(/\b\w/g, (c) => c.toUpperCase()));
	return { pane: shortSlug(words), tab, session: tab };
}

// A local model through Ollama's chat API. Thinking off and a JSON schema keep the answer to
// three short strings (about 1 s warm, about 23-33 s when the model must load first). keep_alive
// unloads it a minute later, so a 60 GB model doesn't sit in memory for pane names.
export const namerPrompt = [
	"Name a terminal pane after the task in the user's first message to a coding agent, working in the named directory. Reply with JSON only.",
	"Name the specific subject of the work, never just the activity: 'Pydantic Error Cleanup', not 'Code Changes'; 'Search Filter Feedback', not 'Review Feedback' or 'PR Review Fixes'.",
	"pane: a lowercase hyphenated slug of one to three words for the task.",
	"tab: a Title Case name of two to five words for the workstream.",
	"session: a short Title Case name for the wider initiative or project the work belongs to, never a PR or issue number.",
	"When the message gives a Reference line, the work is that pull request or issue: tab is the reference followed by two to four words on its subject and what is being done, taken from its title and the request, and pane is the reference slug followed by one or two words.",
	"Formats with a reference: tab 'PR 1520 Search Filter Feedback', pane 'pr-1520-feedback'; tab 'Issue 1530 Award Schema Docs', pane 'issue-1530-docs'; tab 'PR 1540 Auth Refactor Answers', pane 'pr-1540-answers'.",
	"Formats without one: tab 'Pydantic Error Cleanup', pane 'pydantic-errors'; tab 'Laptop Backup Research', pane 'backup-research'.",
].join(" ");

/** The namer's endpoint and model: PI_REX_NAMER_URL / PI_REX_NAMER_MODEL, else agent-config.json's namer role. */
export function namerSettings(env: NodeJS.ProcessEnv = process.env): { url: string; model: string } | undefined {
	let configured: { url: string; model: string } | undefined;
	if (!env.PI_REX_NAMER_URL || !env.PI_REX_NAMER_MODEL) {
		try {
			configured = getNamer(undefined, env);
		} catch {
			configured = undefined;
		}
	}
	const url = env.PI_REX_NAMER_URL ?? configured?.url;
	const model = env.PI_REX_NAMER_MODEL ?? configured?.model;
	return url && model ? { url: url.replace(/\/+$/, ""), model } : undefined;
}

export function ollamaNamer(env: NodeJS.ProcessEnv = process.env, request: typeof fetch = fetch): Namer {
	const settings = namerSettings(env);
	// Without a readable agent config there is no model to ask; the request's words name things.
	if (!settings) return async () => undefined;
	const { url, model } = settings;
	return async (text, directory, ref) => {
		const reference = ref ? `Reference: ${ref.label}${ref.title ? ` — ${ref.title}` : ""}\n` : "";
		try {
			const response = await request(`${url}/api/chat`, {
				method: "POST",
				headers: { "content-type": "application/json" },
				signal: AbortSignal.timeout(90_000),
				body: JSON.stringify({
					model,
					stream: false,
					think: false,
					keep_alive: "1m",
					format: {
						type: "object",
						properties: { pane: { type: "string" }, tab: { type: "string" }, session: { type: "string" } },
						required: ["pane", "tab", "session"],
					},
					messages: [
						{
							role: "system",
							content: namerPrompt,
						},
						{ role: "user", content: `Directory: ${directory}\n${reference}\n${requestText(text)}` },
					],
				}),
			});
			if (!response.ok) return undefined;
			const answer = JSON.parse(((await response.json()) as { message?: { content?: string } }).message?.content ?? "");
			const pane = shortSlug(String(answer.pane ?? ""));
			const tab = title(String(answer.tab ?? ""));
			const session = title(String(answer.session ?? ""));
			return pane && tab ? { pane, tab, session: session || tab } : undefined;
		} catch {
			return undefined;
		}
	};
}

/** What naming from a first request needs; tests replace each part. */
export interface NamingContext {
	run: Run;
	/** The session's ID or, as Rex accepts since 0.1.0-preview.23, the pane's block ID. */
	sessionRef: string;
	blockId: string;
	claims: Claims;
	namer: Namer;
	readTitle: TitleReader;
	/** The working directory's base name, shown to the namer. */
	directory: string;
}

/**
 * Names whatever still has a placeholder, from the first request. When the request names a pull
 * request or issue, every name but the session's starts with it, whatever the namer said. A
 * session whose only tab this is takes the tab's name, unless that name is a reference; otherwise
 * it takes the namer's own session name. The claim marker lets only one agent name a session.
 * Returns the names asked for, or undefined when nothing was open or the pane wasn't found.
 */
export async function nameFromRequest(ctx: NamingContext, request: string): Promise<Wanted | undefined> {
	const { run, sessionRef, blockId, claims } = ctx;
	const view = await run(["session", "inspect", sessionRef, "--json"]);
	const loc = view.code === 0 ? locate(JSON.parse(view.stdout), blockId) : undefined;
	if (!loc) return undefined;
	const sessionId = loc.sessionId || sessionRef;
	const paneOpen = placeholder.pane(loc.pane);
	const tabOpen = placeholder.tab(loc.tab);
	const sessionOpen = placeholder.session(loc.session) && !claims.has(sessionId);
	if (!paneOpen && !tabOpen && !sessionOpen) return undefined;
	const ref = findReference(requestText(request));
	if (ref?.github) ref.title = await ctx.readTitle(ref.github.repo, ref.github.number).catch(() => undefined);
	const proposed = withReference((await ctx.namer(request, ctx.directory, ref)) ?? wordsNames(request), ref);
	const want: Wanted = {};
	if (paneOpen && proposed.pane) want.pane = proposed.pane;
	if (tabOpen && proposed.tab) want.tab = proposed.tab;
	const sessionName = loc.tabs === 1 && tabOpen && !ref ? proposed.tab : proposed.session;
	if (sessionOpen && sessionName) want.session = sessionName;
	await applyNames(run, sessionId, blockId, want, claims);
	return want;
}

/** The longest request handed to the command line; the namer reads at most 2000 characters. */
export const maxRequestArg = 8000;

/** Arguments that make this module, run directly, name one pane from a request. */
export function namingArgs(blockId: string, sessionRef: string, directory: string, request: string): string[] {
	return ["name", "--block", blockId, "--session", sessionRef, "--directory", directory, "--request", request.slice(0, maxRequestArg)];
}

/** The command-line entry: `name --block B [--session S] [--directory D] --request TEXT`. */
export async function main(argv: string[], env: NodeJS.ProcessEnv = process.env): Promise<number> {
	if (argv[0] !== "name") return 2;
	const opt = (flag: string) => {
		const at = argv.indexOf(flag);
		return at >= 0 ? argv[at + 1] : undefined;
	};
	const blockId = opt("--block") || env.REX_BLOCK;
	const request = opt("--request");
	if (!blockId || !request?.trim() || env.PI_REX_NO_RENAME === "1") return 0;
	const effectiveEnv = rexEnv(env);
	await nameFromRequest({
		run: rexRunner(rexCommand(effectiveEnv), effectiveEnv),
		sessionRef: opt("--session") || env.REX_SESSION || blockId,
		blockId,
		claims: fileClaims(undefined, undefined, env),
		namer: ollamaNamer(env),
		readTitle: ghTitle(),
		directory: opt("--directory") ?? "",
	}, request).catch(() => undefined);
	return 0;
}

function runDirectly(): boolean {
	try {
		return !!process.argv[1] && realpathSync(process.argv[1]) === realpathSync(fileURLToPath(import.meta.url));
	} catch {
		return false;
	}
}

// No top-level await: Pi loads this module through jiti, which may compile it to CommonJS.
if (runDirectly()) void main(process.argv.slice(2)).then((code) => (process.exitCode = code));
