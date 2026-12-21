#!/usr/bin/env node
// The Antigravity CLI's Rex hook, for its SessionStart and PreInvocation events: the counterpart
// of Pi's pi-rex.ts and native OSC 7577 resume reporting. It reads the event's camelCase JSON on
// stdin and writes strict camelCase protojson on stdout (an unknown key fails the CLI's parse),
// always exiting 0 so a failure here never blocks a turn.
//   SessionStart   reports the conversation to Rex via OSC 7577 (when OSC7577_TOKEN is set), and,
//                  inside a Rex pane, gives the model Rex's own briefing plus the rule that pane
//                  names are not its to change.
//   PreInvocation  re-reports OSC 7577 at invocationNum 0 (so /resume or /new updates Rex), and at
//                  the start of a conversation's first turn starts the shared namer
//                  (dot-agents/lib/rex-namer.ts) detached, so the model call never waits for it.
// AGENT_HOOKS_DISABLE=1 makes every event a no-op; PI_REX_NO_RENAME=1 turns off the briefing
// and the naming but keeps OSC 7577 resume reporting.
import { execFile, execFileSync, spawn } from "node:child_process";
import { createHash } from "node:crypto";
import { constants as fsConstants, closeSync, mkdirSync, openSync, realpathSync, writeFileSync, writeSync } from "node:fs";
import { homedir } from "node:os";
import { basename, dirname, join } from "node:path";
import { fileURLToPath } from "node:url";
import { briefing, namingArgs, renameRule, rexCommand, rexEnv } from "../lib/rex-namer.ts";

type Env = NodeJS.ProcessEnv;

/** The fields of an Antigravity hook event this hook reads. */
export interface HookEvent {
	hookEventName?: string;
	conversationId?: string;
	cwd?: string;
	workspacePaths?: string[];
	artifactDirectoryPath?: string;
	lastUserInput?: string;
	invocationNum?: number;
	initialNumSteps?: number;
}

/** A process's parent PID, controlling TTY, and command name; undefined when it can't be read. */
export type ParentLookup = (pid: number) => { ppid: number; tty: string; comm: string } | undefined;

export const psParent: ParentLookup = (pid) => {
	try {
		const out = execFileSync("ps", ["-o", "ppid=,tty=,comm=", "-p", String(pid)], { encoding: "utf8", timeout: 2000 });
		const line = out.split("\n").find((l) => l.trim())?.trim() ?? "";
		const m = /^(\d+)\s+(\S+)\s+(.+)$/.exec(line);
		return m ? { ppid: Number(m[1]), tty: m[2], comm: m[3].trim() } : undefined;
	} catch {
		return undefined;
	}
};

const AGY_NAMES = new Set(["agy", "antigravity-cli"]);
const UUID_RE = /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i;
const CONTROL_RE = /[\u0000-\u001f\u007f-\u009f]/;
const MAX_OSC7577_BYTES = 2048;

/**
 * The PID and controlling TTY of the nearest `agy` process above `start` (the hook's parent, a
 * `sh -c` the CLI spawns). Undefined outside `agy`.
 * AGY_REX_HOOK_AGY_PID and AGY_REX_HOOK_TTY override the lookup, for tests.
 */
export function findAgyProcess(start: number = process.ppid, lookup: ParentLookup = psParent, env: Env = process.env): { pid: number; tty?: string } | undefined {
	if (env.AGY_REX_HOOK_AGY_PID !== undefined) {
		const pid = Number(env.AGY_REX_HOOK_AGY_PID);
		return Number.isInteger(pid) && pid > 1 ? { pid, tty: env.AGY_REX_HOOK_TTY || undefined } : undefined;
	}
	const seen = new Set<number>();
	let pid = start;
	for (let depth = 0; pid > 1 && depth < 16 && !seen.has(pid); depth++) {
		seen.add(pid);
		const info = lookup(pid);
		if (!info) return undefined;
		if (AGY_NAMES.has(basename(info.comm))) return { pid, tty: env.AGY_REX_HOOK_TTY || info.tty };
		pid = info.ppid;
	}
	return undefined;
}

/** Resolve a `ps` TTY name (or absolute path override in tests) to a writable path. */
export function ttyDevicePath(tty: string | undefined): string | undefined {
	if (!tty || CONTROL_RE.test(tty)) return undefined;
	const value = tty.trim();
	if (!value || /^\?+$/.test(value) || value === "-" || value.includes("..")) return undefined;
	if (value.startsWith("/")) return value;
	if (/^[A-Za-z0-9._/-]+$/.test(value)) return `/dev/${value}`;
	return undefined;
}

/** Format a signed OSC 7577 Program Resume Protocol sequence within the 2048-byte spec limit. */
export function formatOsc7577(params: { pid: number; time: number; argv: string[]; cwd?: string; token: string }): string | undefined {
	const { pid, time, argv, cwd, token } = params;
	if (!Number.isInteger(pid) || pid <= 0) return undefined;
	if (!Number.isInteger(time) || time <= 0) return undefined;
	if (!argv.length || !argv[0] || !token) return undefined;
	if (argv.some((arg) => CONTROL_RE.test(arg))) return undefined;

	const encodedArgv = argv.map((arg) => Buffer.from(arg, "utf8").toString("base64")).join(",");
	const validCwd = cwd && cwd.startsWith("/") && !CONTROL_RE.test(cwd)
		? Buffer.from(cwd, "utf8").toString("base64")
		: undefined;

	const encode = (includeCwd: boolean): string => {
		const cwdPart = includeCwd && validCwd ? `:cwd=${validCwd}` : "";
		const body = `pid=${pid}:time=${time}:argv=${encodedArgv}${cwdPart}`;
		const mac = createHash("sha256").update(`${body}:${token}`, "utf8").digest("hex");
		return `\x1b]7577;${body}:mac=${mac}\x1b\\`;
	};

	const withCwd = encode(true);
	if (Buffer.byteLength(withCwd, "utf8") <= MAX_OSC7577_BYTES) return withCwd;
	if (validCwd) {
		const withoutCwd = encode(false);
		if (Buffer.byteLength(withoutCwd, "utf8") <= MAX_OSC7577_BYTES) return withoutCwd;
	}
	return undefined;
}

export function writeTty(ttyPath: string, data: string): void {
	const fd = openSync(ttyPath, fsConstants.O_WRONLY | fsConstants.O_NOCTTY | fsConstants.O_NONBLOCK);
	try {
		writeSync(fd, data, null, "utf8");
	} finally {
		closeSync(fd);
	}
}

/** Runs the rex CLI; tests replace it. */
export type RexText = (args: string[], env: Env) => Promise<string>;

const rexText: RexText = (args, env) =>
	new Promise((done) =>
		execFile(rexCommand(env), ["--autostart=false", "--timeout", "2s", ...args], { timeout: 3000, maxBuffer: 1024 * 1024, env }, (err, stdout) =>
			done(err ? "" : String(stdout ?? ""))),
	);

/** Starts the namer detached; tests replace it. */
export type Launch = (args: string[], env: Env) => void;

const namerPath = () => join(dirname(dirname(realpathSync(fileURLToPath(import.meta.url)))), "lib/rex-namer.ts");

const launchNamer: Launch = (args, env) => {
	const child = spawn(process.execPath, [namerPath(), ...args], { detached: true, stdio: "ignore", env });
	child.on("error", () => {});
	child.unref();
};

/** The marker that a conversation's naming already started, so later turns don't repeat it. */
export function firedMarker(event: HookEvent, env: Env = process.env): string {
	const id = (event.conversationId ?? "").replace(/[^\w.-]/g, "_");
	if (event.artifactDirectoryPath) return join(event.artifactDirectoryPath, "scratch", ".rex-namer-fired");
	return join(env.XDG_STATE_HOME || join(env.HOME || homedir(), ".local/state"), "rex-namer/agy-fired", id);
}

/** Take the marker; true only for the first caller. */
function takeMarker(path: string): boolean {
	try {
		mkdirSync(dirname(path), { recursive: true, mode: 0o700 });
		writeFileSync(path, new Date().toISOString() + "\n", { flag: "wx", mode: 0o600 });
		return true;
	} catch {
		return false;
	}
}

export interface Deps {
	env: Env;
	agyProcess: () => { pid: number; tty?: string } | undefined;
	writeTty: (ttyPath: string, sequence: string) => void;
	now?: () => number;
	rex: RexText;
	launch: Launch;
	/** The enclosing Rex server's endpoint, for when Rex set no REX_SERVER; tests replace it. */
	rexServer?: () => string | undefined;
}

function reportResume(event: HookEvent, deps: Deps): boolean {
	const token = deps.env.OSC7577_TOKEN?.trim();
	const conversationId = event.conversationId?.trim();
	if (!token || !conversationId || !UUID_RE.test(conversationId)) return false;
	const proc = deps.agyProcess();
	const ttyPath = ttyDevicePath(proc?.tty);
	if (!proc || !ttyPath) return false;
	const sequence = formatOsc7577({
		pid: proc.pid,
		time: Math.floor((deps.now?.() ?? Date.now()) / 1000),
		argv: ["agy", "--conversation", conversationId],
		cwd: event.cwd || event.workspacePaths?.[0],
		token,
	});
	if (!sequence) return false;
	try {
		deps.writeTty(ttyPath, sequence);
		return true;
	} catch {
		// Resume reporting is best-effort; never block a turn.
		return false;
	}
}

/** Handle one event; the result is the protojson object to print. */
export async function handle(event: HookEvent, deps: Deps): Promise<Record<string, unknown>> {
	const { env } = deps;
	if (env.AGENT_HOOKS_DISABLE === "1") return {};
	const naming = !!env.REX_BLOCK && env.PI_REX_NO_RENAME !== "1";
	if (event.hookEventName === "SessionStart") {
		reportResume(event, deps);
		if (!naming) return {};
		const rex = briefing(await deps.rex(["__internal", "session-start", "--agent", "agy", "--feature-session-naming=false"], rexEnv(env, deps.rexServer)).catch(() => ""));
		const text = rex ? `${rex}\n\n${renameRule}` : "";
		return text ? { injectSteps: [{ systemMessage: { systemMessage: text } }] } : {};
	}
	if (event.hookEventName === "PreInvocation") {
		if (event.invocationNum === 0 || event.invocationNum === undefined) reportResume(event, deps);
		const request = (event.lastUserInput ?? "").trim();
		if (naming && event.invocationNum === 0 && request && event.conversationId && takeMarker(firedMarker(event, env))) {
			const directory = basename(event.cwd || event.workspacePaths?.[0] || process.cwd());
			try {
				// The namer runs detached and is reparented away from the pane, so it can't find the
				// enclosing Rex server itself; resolve REX_SERVER here and hand it over.
				deps.launch(namingArgs(env.REX_BLOCK!, env.REX_SESSION || env.REX_BLOCK!, directory, request), rexEnv(env, deps.rexServer));
			} catch {
				// Naming is a nicety; the turn goes ahead.
			}
		}
		return {};
	}
	return {};
}

function readStdin(): Promise<string> {
	return new Promise((done) => {
		if (process.stdin.isTTY) return done("");
		let text = "";
		process.stdin.setEncoding("utf8");
		process.stdin.on("data", (chunk) => (text += chunk));
		process.stdin.on("end", () => done(text));
		process.stdin.on("error", () => done(text));
	});
}

export async function main(argv: string[] = process.argv.slice(2), env: Env = process.env): Promise<void> {
	let out: Record<string, unknown> = {};
	try {
		if (env.AGENT_HOOKS_DISABLE !== "1") {
			let event: HookEvent = {};
			try {
				event = JSON.parse((await readStdin()) || "{}");
			} catch {
				event = {};
			}
			const flag = argv.indexOf("--event");
			if (!event.hookEventName && flag >= 0) event.hookEventName = argv[flag + 1];
			out = await handle(event, {
				env,
				agyProcess: () => findAgyProcess(process.ppid, psParent, env),
				writeTty,
				rex: rexText,
				launch: launchNamer,
			});
		}
	} catch {
		out = {};
	}
	process.stdout.write(JSON.stringify(out) + "\n");
}

function runDirectly(): boolean {
	try {
		return !!process.argv[1] && realpathSync(process.argv[1]) === realpathSync(fileURLToPath(import.meta.url));
	} catch {
		return false;
	}
}

if (runDirectly()) void main();
