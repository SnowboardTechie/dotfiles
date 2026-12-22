// Tests for dot-pi/agent/extensions/vault-capture.ts (Jev-gated workspace vault capture).
// Run: node --test tests/test-vault-capture.ts
import { test } from "node:test";
import assert from "node:assert/strict";
import { mkdtempSync, mkdirSync, realpathSync, rmSync, symlinkSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import init, {
	extractRecentTurns,
	findWorkspaceVault,
	shouldCapture,
	touchesVault,
	type VaultInfo,
} from "../dot-pi/agent/extensions/vault-capture.ts";

function makeTempTree(): { root: string; cleanup: () => void } {
	const root = realpathSync(mkdtempSync(join(tmpdir(), "vault-capture-test-")));
	return { root, cleanup: () => rmSync(root, { recursive: true, force: true }) };
}

function makeWorkspace(root: string) {
	const home = join(root, "home");
	const ws = join(home, "code", "alpha-workspace");
	const vault = join(ws, "vault");
	const repo = join(ws, "repos", "app");
	const sub = join(repo, "src", "deep");
	mkdirSync(join(vault, "decisions"), { recursive: true });
	mkdirSync(sub, { recursive: true });
	writeFileSync(join(vault, "INDEX.md"), "# Index\n");
	symlinkSync("../../vault", join(repo, "vault"));
	return { home, ws, vault, repo, sub };
}

const LONG_ANSWER =
	"Checked .git/config and confirmed extensions.worktreeconfig bumped core.repositoryformatversion to 1, which makes tea reject the repository and p10k gitstatusd silently drop the git segment. Unsetting extensions.worktreeConfig and resetting format version to 0 fixes both.";

function msg(id: string, role: "user" | "assistant", text: string) {
	return {
		id,
		type: "message",
		message: {
			role,
			content: [{ type: "text", text }],
		},
	};
}

function jevAnswers(durable: number, resting: number, adopted: number) {
	return {
		durable_knowledge: { type: "bool", probability: durable },
		resting_point: { type: "bool", probability: resting },
		adopted_or_verified: { type: "bool", probability: adopted },
	};
}

function createHarness(opts: {
	cwd: string;
	homeDir: string;
	mode?: "tui" | "print" | "rpc";
	jevAvailable?: boolean;
	classify?: (model: any, context: any, options: any) => Promise<any>;
	confirmResult?: boolean;
	env?: NodeJS.ProcessEnv;
}) {
	const handlers = new Map<string, Function[]>();
	const sentMessages: any[] = [];
	const notifications: Array<{ text: string; level: string }> = [];
	const confirms: Array<{ title: string; message: string }> = [];
	let branch: any[] = [];

	const pi = {
		on: (name: string, fn: Function) => {
			handlers.set(name, [...(handlers.get(name) ?? []), fn]);
		},
		sendMessage: (message: any, sendOpts?: any) => {
			sentMessages.push({ message, sendOpts });
		},
	};

	const jevModel = { provider: "typesafe", id: "jev-latest", type: "classifier" };
	let classifyCalls: any[] = [];

	const ctx: any = {
		mode: opts.mode ?? "tui",
		hasUI: (opts.mode ?? "tui") !== "print",
		cwd: opts.cwd,
		sessionManager: {
			getBranch: () => branch,
			getLeafId: () => branch.at(-1)?.id ?? null,
		},
		ui: {
			notify: (text: string, level: string) => notifications.push({ text, level }),
			confirm: async (title: string, message: string) => {
				confirms.push({ title, message });
				return opts.confirmResult ?? false;
			},
		},
		modelRegistry: {
			getAvailableOfType: async (type: string, provider?: string) => {
				if (opts.jevAvailable === false) return [];
				if (type === "classifier" && (!provider || provider === "typesafe")) return [jevModel];
				return [];
			},
			classify: async (model: any, context: any, callOpts: any) => {
				classifyCalls.push({ model, context, callOpts });
				if (opts.classify) return opts.classify(model, context, callOpts);
				return { stopReason: "stop", answers: jevAnswers(0.9, 0.9, 0.9) };
			},
		},
	};

	init(pi as never, { homeDir: opts.homeDir, timeoutMs: 2_000, env: opts.env ?? {} });

	const emit = async (name: string, event: any = {}) => {
		let last;
		for (const fn of handlers.get(name) ?? []) last = await fn(event, ctx);
		return last;
	};

	return {
		emit,
		ctx,
		setBranch: (next: any[]) => {
			branch = next;
		},
		getClassifyCalls: () => classifyCalls,
		sentMessages,
		notifications,
		confirms,
	};
}

test("findWorkspaceVault discovers direct, ancestor, symlinked, and inside-vault paths while stopping before home", () => {
	const { root, cleanup } = makeTempTree();
	try {
		const { home, ws, vault, repo, sub } = makeWorkspace(root);
		mkdirSync(join(home, "vault"), { recursive: true });
		mkdirSync(join(home, "code", "no-vault-repo"), { recursive: true });

		const fromWs = findWorkspaceVault(ws, home);
		assert.equal(fromWs?.realPath, vault);
		assert.equal(fromWs?.workspaceName, "alpha-workspace");

		const fromRepo = findWorkspaceVault(repo, home);
		assert.equal(fromRepo?.path, join(repo, "vault"));
		assert.equal(fromRepo?.realPath, vault);
		assert.equal(fromRepo?.workspaceName, "alpha-workspace");

		const fromDeep = findWorkspaceVault(sub, home);
		assert.equal(fromDeep?.realPath, vault);

		const fromVault = findWorkspaceVault(vault, home);
		assert.equal(fromVault?.realPath, vault);

		// Must not match ~/vault or escape past homeDir
		assert.equal(findWorkspaceVault(join(home, "code", "no-vault-repo"), home), undefined);
		assert.equal(findWorkspaceVault(home, home), undefined);
	} finally {
		cleanup();
	}
});

test("touchesVault recognises vault edits, new files through symlinks, and write/commit bash commands while ignoring reads", () => {
	const { root, cleanup } = makeTempTree();
	try {
		const { home, vault, repo } = makeWorkspace(root);
		const info = findWorkspaceVault(repo, home) as VaultInfo;

		assert.ok(touchesVault("edit", { path: "vault/INDEX.md" }, info, repo));
		assert.ok(touchesVault("write", { path: "vault/decisions/2026-12-14-new.md" }, info, repo));
		assert.ok(touchesVault("write", { path: join(vault, "notes", "brand-new.md") }, info, repo));
		assert.ok(!touchesVault("edit", { path: "README.md" }, info, repo));
		assert.ok(!touchesVault("read", { path: "vault/INDEX.md" }, info, repo));

		assert.ok(touchesVault("bash", { command: `git -C "${vault}" add -A && git -C "${vault}" commit -m "Update"` }, info, repo));
		assert.ok(touchesVault("bash", { command: `cat > vault/note.md <<'EOF'\nhi\nEOF` }, info, repo));
		assert.ok(!touchesVault("bash", { command: `ls -la vault/ && cat vault/INDEX.md` }, info, repo));
		assert.ok(!touchesVault("bash", { command: `git commit -m "Fix app"` }, info, repo));
	} finally {
		cleanup();
	}
});

test("extractRecentTurns filters non-prose blocks, slices after watermark, and bounds size", () => {
	const entries = [
		msg("e1", "user", "First question"),
		{
			id: "e2",
			type: "message",
			message: {
				role: "assistant",
				content: [
					{ type: "thinking", thinking: "secret reasoning" },
					{ type: "toolCall", name: "read", arguments: {} },
					{ type: "text", text: "First answer" },
				],
			},
		},
		{ id: "e3", type: "custom_message", customType: "vault-capture", content: "hidden" },
		{ id: "e4", type: "message", message: { role: "toolResult", content: [{ type: "text", text: "raw output" }] } },
		msg("e5", "user", "Second question"),
		msg("e6", "assistant", "Second answer with details"),
	];

	const full = extractRecentTurns(entries);
	assert.equal(full.turns.length, 4);
	assert.equal(full.turns[1].text, "First answer");
	assert.equal(full.latestEntryId, "e6");

	const after = extractRecentTurns(entries, "e2");
	assert.deepEqual(
		after.turns.map((t) => t.text),
		["Second question", "Second answer with details"],
	);
	assert.equal(after.assistantChars, "Second answer with details".length);

	// Unknown watermark falls back to branch
	const unknown = extractRecentTurns(entries, "missing-id");
	assert.equal(unknown.turns.length, 4);
});

test("shouldCapture enforces calibrated thresholds and optional resting requirement", () => {
	assert.ok(shouldCapture(jevAnswers(0.84, 0.93, 0.56)));
	assert.ok(!shouldCapture(jevAnswers(0.64, 0.93, 0.89)));
	assert.ok(!shouldCapture(jevAnswers(0.89, 0.64, 0.89)));
	assert.ok(!shouldCapture(jevAnswers(0.89, 0.93, 0.49)));
	assert.ok(shouldCapture(jevAnswers(0.89, 0.1, 0.89), { requireResting: false }));
});

test("agent_before_settle continues once on durable resting turns and stops after the capture turn", async () => {
	const { root, cleanup } = makeTempTree();
	try {
		const { home, repo, vault } = makeWorkspace(root);
		const h = createHarness({ cwd: repo, homeDir: home });
		await h.emit("session_start", { reason: "startup" });
		await h.emit("before_agent_start", { messageType: "user" });
		h.setBranch([msg("u1", "user", "Why does tea fail with worktreeconfig?"), msg("a1", "assistant", LONG_ANSWER)]);

		const r: any = await h.emit("agent_before_settle", { entries: [] });
		assert.equal(r.continue, true);
		assert.equal(r.entries[0].customType, "vault-capture");
		assert.equal(r.entries[0].display, false);
		assert.ok(r.entries[0].content.includes(vault));
		assert.equal(h.getClassifyCalls().length, 1);

		// When the continuation turn finishes (even if agent declines to write), no loop occurs
		h.setBranch([
			msg("u1", "user", "Why does tea fail with worktreeconfig?"),
			msg("a1", "assistant", LONG_ANSWER),
			msg("a2", "assistant", "Already documented; no vault change needed."),
		]);
		const r2 = await h.emit("agent_before_settle", { entries: [] });
		assert.equal(r2, undefined);
		assert.equal(h.getClassifyCalls().length, 1);
	} finally {
		cleanup();
	}
});

test("skips Jev when vault was already edited during the run", async () => {
	const { root, cleanup } = makeTempTree();
	try {
		const { home, repo } = makeWorkspace(root);
		const h = createHarness({ cwd: repo, homeDir: home });
		await h.emit("session_start", { reason: "startup" });
		await h.emit("before_agent_start", { messageType: "user" });
		await h.emit("tool_result", { toolName: "edit", input: { path: "vault/INDEX.md" }, isError: false });
		h.setBranch([msg("u1", "user", "Investigate X"), msg("a1", "assistant", LONG_ANSWER)]);

		assert.equal(await h.emit("agent_before_settle", { entries: [] }), undefined);
		assert.equal(h.getClassifyCalls().length, 0);
	} finally {
		cleanup();
	}
});

test("preserves watermark on mid-discussion turns so proposal + confirmation classify together, while advancing on routine resting turns", async () => {
	const { root, cleanup } = makeTempTree();
	try {
		const { home, repo } = makeWorkspace(root);
		let step = 0;
		const h = createHarness({
			cwd: repo,
			homeDir: home,
			classify: async () => {
				step += 1;
				if (step === 1) return { stopReason: "stop", answers: jevAnswers(0.25, 0.08, 0.1) }; // mid-discussion
				if (step === 2) return { stopReason: "stop", answers: jevAnswers(0.88, 0.92, 0.9) }; // confirmed!
				return { stopReason: "stop", answers: jevAnswers(0.05, 0.95, 0.6) }; // routine resting
			},
		});

		await h.emit("session_start", { reason: "startup" });
		await h.emit("before_agent_start", { messageType: "user" });
		const t1 = [msg("u1", "user", "How should we gate vault capture?"), msg("a1", "assistant", LONG_ANSWER)];
		h.setBranch(t1);
		assert.equal(await h.emit("agent_before_settle", { entries: [] }), undefined);

		// Next turn: user approves; classifier must see both turn 1 and turn 2
		await h.emit("before_agent_start", { messageType: "user" });
		const t2 = [...t1, msg("u2", "user", "Yes, let's standardize on Jev."), msg("a2", "assistant", LONG_ANSWER)];
		h.setBranch(t2);
		const r2: any = await h.emit("agent_before_settle", { entries: [] });
		assert.equal(r2?.continue, true);
		assert.equal(h.getClassifyCalls()[1].context.state.recent_turns.length, 4);
		// Finish capture turn
		await h.emit("agent_before_settle", { entries: [] });

		// Routine resting turn advances watermark
		await h.emit("before_agent_start", { messageType: "user" });
		const t3 = [...t2, msg("u3", "user", "Check typo"), msg("a3", "assistant", LONG_ANSWER)];
		h.setBranch(t3);
		assert.equal(await h.emit("agent_before_settle", { entries: [] }), undefined);
		assert.equal(h.getClassifyCalls().length, 3);

		// Tiny follow-up after routine resting turn does not re-check t3
		await h.emit("before_agent_start", { messageType: "user" });
		h.setBranch([...t3, msg("u4", "user", "Thanks"), msg("a4", "assistant", "Done.")]);
		assert.equal(await h.emit("agent_before_settle", { entries: [] }), undefined);
		assert.equal(h.getClassifyCalls().length, 3);
	} finally {
		cleanup();
	}
});

test("stays silent in non-TUI modes, when disabled via env, or when Jev fails", async () => {
	const { root, cleanup } = makeTempTree();
	try {
		const { home, repo } = makeWorkspace(root);

		const headless = createHarness({ cwd: repo, homeDir: home, mode: "print" });
		await headless.emit("session_start", { reason: "startup" });
		headless.setBranch([msg("u1", "user", "Q"), msg("a1", "assistant", LONG_ANSWER)]);
		assert.equal(await headless.emit("agent_before_settle", { entries: [] }), undefined);
		assert.equal(headless.getClassifyCalls().length, 0);

		const disabled = createHarness({ cwd: repo, homeDir: home, env: { PI_VAULT_CAPTURE: "0" } });
		disabled.setBranch([msg("u1", "user", "Q"), msg("a1", "assistant", LONG_ANSWER)]);
		assert.equal(await disabled.emit("agent_before_settle", { entries: [] }), undefined);
		assert.equal(disabled.getClassifyCalls().length, 0);

		const reviewer = createHarness({ cwd: repo, homeDir: home, env: { AGENT_HOOKS_DISABLE: "1" } });
		reviewer.setBranch([msg("u1", "user", "Q"), msg("a1", "assistant", LONG_ANSWER)]);
		assert.equal(await reviewer.emit("agent_before_settle", { entries: [] }), undefined);
		assert.equal(reviewer.getClassifyCalls().length, 0);

		const failing = createHarness({
			cwd: repo,
			homeDir: home,
			classify: async () => {
				throw new Error("network timeout");
			},
		});
		await failing.emit("session_start", { reason: "startup" });
		failing.setBranch([msg("u1", "user", "Q"), msg("a1", "assistant", LONG_ANSWER)]);
		assert.equal(await failing.emit("agent_before_settle", { entries: [] }), undefined);
	} finally {
		cleanup();
	}
});

test("warns once and skips without falling back when typesafe/jev-latest is unavailable", async () => {
	const { root, cleanup } = makeTempTree();
	try {
		const { home, repo } = makeWorkspace(root);
		const h = createHarness({ cwd: repo, homeDir: home, jevAvailable: false });
		await h.emit("session_start", { reason: "startup" });
		h.setBranch([msg("u1", "user", "Q"), msg("a1", "assistant", LONG_ANSWER)]);

		assert.equal(await h.emit("agent_before_settle", { entries: [] }), undefined);
		assert.equal(await h.emit("agent_before_settle", { entries: [] }), undefined);
		assert.equal(h.getClassifyCalls().length, 0);
		assert.equal(h.notifications.length, 1);
		assert.match(h.notifications[0].text, /typesafe\/jev-latest unavailable/);
	} finally {
		cleanup();
	}
});

test("session_before_switch confirms before switching and triggers capture when accepted", async () => {
	const { root, cleanup } = makeTempTree();
	try {
		const { home, repo } = makeWorkspace(root);
		const accept = createHarness({
			cwd: repo,
			homeDir: home,
			confirmResult: true,
			// Even with low resting_point, switching still checks durable + adopted
			classify: async () => ({ stopReason: "stop", answers: jevAnswers(0.86, 0.2, 0.8) }),
		});
		await accept.emit("session_start", { reason: "startup" });
		accept.setBranch([msg("u1", "user", "Why X?"), msg("a1", "assistant", LONG_ANSWER)]);

		const res: any = await accept.emit("session_before_switch", { reason: "new" });
		assert.deepEqual(res, { cancel: true });
		assert.equal(accept.confirms.length, 1);
		await new Promise((resolve) => setTimeout(resolve, 10));
		assert.equal(accept.sentMessages.length, 1);
		assert.equal(accept.sentMessages[0].message.customType, "vault-capture");
		assert.equal(accept.sentMessages[0].sendOpts.triggerTurn, true);

		const decline = createHarness({
			cwd: repo,
			homeDir: home,
			confirmResult: false,
			classify: async () => ({ stopReason: "stop", answers: jevAnswers(0.86, 0.2, 0.8) }),
		});
		await decline.emit("session_start", { reason: "startup" });
		decline.setBranch([msg("u1", "user", "Why X?"), msg("a1", "assistant", LONG_ANSWER)]);
		assert.equal(await decline.emit("session_before_switch", { reason: "resume" }), undefined);
		assert.equal(decline.sentMessages.length, 0);
	} finally {
		cleanup();
	}
});
