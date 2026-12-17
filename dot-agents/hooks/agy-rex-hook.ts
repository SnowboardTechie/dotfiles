#!/usr/bin/env node
// The Antigravity CLI's Rex hook, for its SessionStart and PreInvocation events: the counterpart
// of Pi's pi-rex.ts and rex-agent-sessions.ts. It reads the event's camelCase JSON on stdin and
// writes strict camelCase protojson on stdout (an unknown key fails the CLI's parse), always
// exiting 0 so a failure here never blocks a turn.
//   SessionStart   records which conversation this `agy` process runs, for restoring it after a
//                  Rex server restart, and, inside a Rex pane, gives the model Rex's own briefing
//                  plus the rule that pane names are not its to change.
//   PreInvocation  re-records the conversation when it changed (/resume), and at the start of a
//                  conversation's first turn starts the shared namer (dot-agents/lib/rex-namer.ts)
//                  detached, so the model call never waits for it.
// AGENT_HOOKS_DISABLE=1 makes every event a no-op; PI_REX_NO_RENAME=1 turns off the briefing
// and the naming but keeps the restore record.
// The record goes to ${XDG_STATE_HOME:-~/.local/state}/rex-agent-sessions/agy/<agy pid>.json,
// where scripts/rex-agent-sessions.py looks for it under the PID Rex reports for the pane.
import { execFile, execFileSync, spawn } from "node:child_process";
import { chmodSync, mkdirSync, readFileSync, realpathSync, renameSync, writeFileSync } from "node:fs";
import { homedir } from "node:os";
import { basename, dirname, join } from "node:path";
import { fileURLToPath } from "node:url";
import { briefing, discoverRexServer, namingArgs, renameRule, rexCommand, rexEnv } from "../lib/rex-namer.ts";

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

/** A process's parent PID and command name; undefined when it can't be read. */
export type ParentLookup = (pid: number) => { ppid: number; comm: string } | undefined;

export const psParent: ParentLookup = (pid) => {
	try {
		const out = execFileSync("ps", ["-o", "ppid=,comm=", "-p", String(pid)], { encoding: "utf8", timeout: 2000 }).trim();
		const m = /^(\d+)\s+(.+)$/.exec(out);
		return m ? { ppid: Number(m[1]), comm: m[2].trim() } : undefined;
	} catch {
		return undefined;
	}
};

const AGY_NAMES = new Set(["agy", "antigravity-cli"]);

/**
 * The PID of the nearest `agy` process above `start` (the hook's parent, a `sh -c` the CLI spawns):
 * the PID Rex reports as the pane's foreground process. Undefined outside `agy`.
 * AGY_REX_HOOK_AGY_PID overrides the walk, for tests.
 */
export function findAgyPid(start: number = process.ppid, lookup: ParentLookup = psParent, env: Env = process.env): number | undefined {
	if (env.AGY_REX_HOOK_AGY_PID !== undefined) {
		const pid = Number(env.AGY_REX_HOOK_AGY_PID);
		return Number.isInteger(pid) && pid > 1 ? pid : undefined;
	}
	let pid = start;
	for (let depth = 0; pid > 1 && depth < 16; depth++) {
		const info = lookup(pid);
		if (!info) return undefined;
		if (AGY_NAMES.has(basename(info.comm))) return pid;
		pid = info.ppid;
	}
	return undefined;
}

export function sessionsDir(env: Env = process.env): string {
	return join(env.XDG_STATE_HOME || join(env.HOME || homedir(), ".local/state"), "rex-agent-sessions/agy");
}

export interface PidRecord {
	schema_version: 1;
	agent: "agy";
	pid: number;
	conversation_id: string;
	cwd: string;
	rex_block: string;
	updated_at: string;
}

export function readRecord(pid: number, env: Env = process.env): PidRecord | undefined {
	try {
		return JSON.parse(readFileSync(join(sessionsDir(env), `${pid}.json`), "utf8"));
	} catch {
		return undefined;
	}
}

/** Write the restore record atomically, unless it already holds this conversation and directory. */
export function writeRecord(pid: number, event: HookEvent, env: Env = process.env): boolean {
	const conversationId = event.conversationId ?? "";
	if (!conversationId) return false;
	const cwd = event.cwd || event.workspacePaths?.[0] || "";
	const current = readRecord(pid, env);
	if (current?.conversation_id === conversationId && current.cwd === cwd && current.rex_block === (env.REX_BLOCK ?? "")) return false;
	const dir = sessionsDir(env);
	mkdirSync(dir, { recursive: true, mode: 0o700 });
	chmodSync(dir, 0o700);
	const record: PidRecord = {
		schema_version: 1,
		agent: "agy",
		pid,
		conversation_id: conversationId,
		cwd,
		rex_block: env.REX_BLOCK ?? "",
		updated_at: new Date().toISOString(),
	};
	const target = join(dir, `${pid}.json`);
	const tmp = `${target}.${process.pid}.tmp`;
	writeFileSync(tmp, JSON.stringify(record) + "\n", { mode: 0o600 });
	renameSync(tmp, target);
	return true;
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
	agyPid: () => number | undefined;
	rex: RexText;
	launch: Launch;
	/** The enclosing Rex server's endpoint, for when Rex set no REX_SERVER; tests replace it. */
	rexServer?: () => string | undefined;
}

function recordFor(event: HookEvent, deps: Deps): void {
	if (!event.conversationId) return;
	const pid = deps.agyPid();
	if (pid === undefined) return;
	try {
		writeRecord(pid, event, deps.env);
	} catch {
		// A record that can't be written only costs the restore.
	}
}

/** Handle one event; the result is the protojson object to print. */
export async function handle(event: HookEvent, deps: Deps): Promise<Record<string, unknown>> {
	const { env } = deps;
	if (env.AGENT_HOOKS_DISABLE === "1") return {};
	const naming = !!env.REX_BLOCK && env.PI_REX_NO_RENAME !== "1";
	if (event.hookEventName === "SessionStart") {
		recordFor(event, deps);
		if (!naming) return {};
		const rex = briefing(await deps.rex(["__internal", "session-start", "--agent", "agy", "--feature-session-naming=false"], rexEnv(env, deps.rexServer)).catch(() => ""));
		const text = rex ? `${rex}\n\n${renameRule}` : "";
		return text ? { injectSteps: [{ systemMessage: { systemMessage: text } }] } : {};
	}
	if (event.hookEventName === "PreInvocation") {
		recordFor(event, deps);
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
			out = await handle(event, { env, agyPid: () => findAgyPid(process.ppid, psParent, env), rex: rexText, launch: launchNamer, rexServer: () => discoverRexServer(process.ppid) });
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
