// Pi's counterpart to the SessionStart hook that `rex skill setup` installs for Claude and
// Codex (Rex reports hooks as unsupported for Pi). Inside a Rex pane, an interactive Pi:
//   - is told which Rex session and pane it runs in, with the text Rex itself prints for
//     agents (`rex __internal session-start`), so a Rex upgrade updates it;
//   - names its pane, its tab and the Rex session when the first request arrives, in the
//     background. A local Ollama model reads the request and the working directory's name
//     and proposes the names; without it, the request's first words become them. The model
//     the user talks to has no naming tool and no naming note, so naming costs it no tokens.
//     A session whose only tab this is gets the tab's name. When the request names a pull
//     request or issue (a URL, "PR 1411", "issue 1389", "#123"), the pane and tab names start
//     with it ("PR 1411 Deps Bump Feedback", "pr-1411-feedback"); a GitHub one's title is read
//     with `gh` and given to the model, so the words after the number say what it is about.
// Naming follows how the work is laid out: a session is one initiative ("Pi Durable"), a
// tab is one workstream of it ("Subscription Rename"), a pane is one agent ("w31-9-review", the same
// slug as the Pi session name). Every level is named once, and only while it still carries
// a placeholder: Rex's generated label, or the /split launcher's `split-ab12`. A label set
// by hand or by a launcher is never replaced. The session has one more guard: the first Pi
// to name it leaves a marker, and no Pi names that session again.
// An interactive Pi in a Rex pane also sets PI_CLIPBOARD_OSC52=1, so its copies go out as OSC 52
// too and reach the clipboard of the Mac whose Rex app shows the pane, not only the server Mac's.
// It is set here, not only in a shell profile, because Pis that Rex starts directly (splits,
// launchers, resumes after a server restart) never run one. Pi reads it on every copy.
// Headless Pis (`pi -p`) a session starts inherit REX_BLOCK from its pane, so everything
// here is limited to the TUI.
// The naming itself (placeholders, the Ollama namer, claim markers, renames) lives in
// dot-agents/lib/rex-namer.ts, shared with the Antigravity CLI's hook. Pi loads this file through
// its real path, so the relative import below resolves from the repository even when
// ~/.pi/agent/extensions/pi-rex.ts is a symlink.

import { basename } from "node:path";
import type { ExtensionAPI } from "@earendil-works/pi-coding-agent";
import { applyNames, briefing, fileClaims, ghTitle, nameFromRequest, ollamaNamer, renameRule, rexCommand, rexEnv, rexRunner, slug, type Claims, type Namer, type Run, type TitleReader } from "../../../dot-agents/lib/rex-namer.ts";

export * from "../../../dot-agents/lib/rex-namer.ts";

export default function (
	pi: ExtensionAPI,
	injectedRun?: Run,
	claims: Claims = fileClaims(),
	env: NodeJS.ProcessEnv = process.env,
	namer: Namer = ollamaNamer(env),
	readTitle: TitleReader = ghTitle(),
) {
	// Rex stopped setting REX_SESSION in new terminals in 0.1.0-preview.23 (2026-11-23); since
	// then a block ID stands for the session that holds it wherever Rex takes a session.
	const blockId = env.REX_BLOCK;
	const sessionRef = env.REX_SESSION || blockId;
	if (!sessionRef || !blockId) return;
	// A custom Rex server (`rex server run --listen ...`) sets no REX_SERVER in its panes; find it
	// among Pi's ancestors so rex asks the server that holds this pane. Only for the real runner.
	const run: Run = injectedRun ?? (() => {
		const effectiveEnv = rexEnv(env);
		return rexRunner(rexCommand(effectiveEnv), effectiveEnv);
	})();

	let interactive = false;
	let directory = "";
	// The whole `rex` section, built once per Pi process. A changed section reaches Claude as a
	// mid-conversation system message, which costs a prompt-cache write and, through
	// pi-claude-code, pushed requests past Anthropic's four cache breakpoints ("Found 5").
	let section: string | undefined;
	let namingStarted = false;
	const autoRename = env.PI_REX_NO_RENAME !== "1";
	/** The naming of the first request, exposed so tests can wait for it. */
	let naming: Promise<void> = Promise.resolve();

	// A Pi session that already has a name (`pi --name`, /name, a resumed session) labels
	// its pane without asking a model.
	const labelPaneFromSessionName = async () => {
		const name = pi.getSessionName();
		if (autoRename && interactive && name) await applyNames(run, sessionRef, blockId, { pane: name }, claims).catch(() => {});
	};

	pi.on("session_start", async (_event, ctx) => {
		interactive = ctx.mode === "tui";
		if (!interactive) return;
		env.PI_CLIPBOARD_OSC52 = "1";
		directory = basename(ctx.cwd ?? process.cwd());
		await labelPaneFromSessionName();
	});

	pi.on("session_info_changed", labelPaneFromSessionName);

	const nameFromFirstRequest = async (request: string) => {
		const want = await nameFromRequest({ run, sessionRef, blockId, claims, namer, readTitle, directory }, request);
		if (want?.pane && !pi.getSessionName()) pi.setSessionName(slug(want.pane));
	};

	pi.on("before_agent_start", async (event: any) => {
		if (!interactive) return;
		if (autoRename && !namingStarted && event.messageType !== "custom" && typeof event.prompt === "string" && event.prompt.trim()) {
			namingStarted = true;
			// Not awaited: a cold model takes about 20 s, and the run must not wait for it.
			naming = nameFromFirstRequest(event.prompt).catch(() => {});
		}
		if (section === undefined) {
			try {
				const out = await run(["__internal", "session-start", "--agent", "pi", "--feature-session-naming=false"]);
				const rexText = out.code === 0 ? briefing(out.stdout) : "";
				// Keep only a complete result; an unreachable Rex is asked again next turn.
				if (rexText) section = `${rexText}\n\n${renameRule}`;
			} catch {
				// Rex being unreachable must never block a turn.
			}
		}
		if (section) (event.systemPromptOptions.sections ??= {}).rex = section;
	});
	return { naming: () => naming };
}
