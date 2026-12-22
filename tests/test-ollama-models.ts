// Tests for dot-pi/agent/extensions/ollama-models.ts.
// Run: node --test tests/test-ollama-models.ts
import { test } from "node:test";
import assert from "node:assert/strict";
import ollamaModels, {
  CODE_REPO_ONLY_SKILLS,
  filterOllamaSkills,
  isCodeRepoCwd,
  isSggCwd,
  normalizeToolInputForDedup,
  QWEN4_SAMPLING_BY_THINKING,
  QWEN4_SAMPLING_PARAMS,
  SGG_ONLY_SKILLS,
  stableStringify,
  stripPriorTurnThinking,
  thinkingFingerprint,
} from "../dot-pi/agent/extensions/ollama-models.ts";

async function createHarness(discovered: string[] = ["qwen4-35b-a3b-obliterated:mxfp8", "ilsa/qwen4-35b-a3b-mxfp8:latest"]) {
  const handlers: Record<string, Function> = {};
  const providers: Record<string, any> = {};
  const notes: string[] = [];

  await ollamaModels(
    {
      registerProvider: (name: string, config: any) => {
        providers[name] = config;
      },
      on: (name: string, fn: Function) => {
        handlers[name] = fn;
      },
    } as any,
    {
      discover: async () => discovered,
      hasFile: () => false,
    },
  );

  const ctx = (provider = "ollama", cwd = "/Users/bryan") => ({
    model: { provider, id: "qwen4-35b-a3b-obliterated:mxfp8" },
    cwd,
    hasUI: true,
    ui: { notify: (msg: string) => notes.push(msg) },
  });

  return { handlers, providers, notes, ctx };
}

test("registers Qwen4 models with per-thinking sampling parameters and per-model compat", async () => {
  const h = await createHarness([
    "qwen4-35b-a3b-obliterated:mxfp8",
    "ilsa/qwen4-35b-a3b-mxfp8:latest",
    "other-model:latest",
  ]);
  const ollama = h.providers.ollama;
  assert.ok(ollama);
  assert.equal(ollama.compat, undefined);
  assert.equal(ollama.models.length, 3);

  for (const model of ollama.models.slice(0, 2)) {
    assert.equal(model.reasoning, true);
    assert.equal(model.contextWindow, 1048576);
    assert.equal(model.thinkingLevelMap.off, "none");
    assert.deepEqual(model.compat, { supportsDeveloperRole: false, supportsReasoningEffort: true });
    assert.deepEqual(model.samplingParams, QWEN4_SAMPLING_PARAMS);
    assert.deepEqual(model.samplingParamsByThinkingLevel, QWEN4_SAMPLING_BY_THINKING);
  }
  assert.equal(ollama.models[2].reasoning, false);
  assert.deepEqual(ollama.models[2].compat, { supportsDeveloperRole: false, supportsReasoningEffort: false });
});

test("filterOllamaSkills trims SGG and code skills outside code repos, preserves local skills", () => {
  const all = [
    { name: "rex", filePath: "/Users/bryan/.agents/skills/rex/SKILL.md" },
    { name: "vault-pkm", filePath: "/Users/bryan/.pi/agent/skills/vault-pkm/SKILL.md" },
    { name: "dependency-review", filePath: "/Users/bryan/.pi/agent/skills/dependency-review/SKILL.md" },
    { name: "worktrunk", filePath: "/Users/bryan/.pi/agent/skills/worktrunk/SKILL.md" },
    { name: "pr-self-review", filePath: "/Users/bryan/.pi/agent/skills/pr-self-review/SKILL.md" },
    { name: "local-custom", filePath: "/Users/bryan/.agents/skills/local-custom/SKILL.md" },
    { name: "ship", filePath: "/tmp/my-app/.agents/skills/ship/SKILL.md" },
  ];

  // Home directory: only general skills (global ~/.pi and ~/.agents skills are still filtered)
  const inHome = filterOllamaSkills(all, "/Users/bryan", () => false, "/Users/bryan").map((s) => s.name);
  assert.ok(inHome.includes("rex"));
  assert.ok(inHome.includes("vault-pkm"));
  assert.ok(inHome.includes("local-custom"));
  assert.ok(!inHome.includes("dependency-review"));
  assert.ok(!inHome.includes("worktrunk"));
  assert.ok(!inHome.includes("pr-self-review"));

  // Personal vault: treated as non-code even though it is a git repo
  const inVault = filterOllamaSkills(all, "/Users/bryan/second-brain", () => false, "/Users/bryan").map((s) => s.name);
  assert.ok(inVault.includes("vault-pkm"));
  assert.ok(!inVault.includes("dependency-review"));
  assert.ok(!inVault.includes("worktrunk"));

  // Non-SGG code repo: keeps code skills, drops SGG-only skills
  const inCode = filterOllamaSkills(all, "/Users/bryan/code/dotfiles", () => false, "/Users/bryan").map((s) => s.name);
  assert.ok(inCode.includes("worktrunk"));
  assert.ok(inCode.includes("pr-self-review"));
  assert.ok(!inCode.includes("dependency-review"));

  // SGG repo: keeps all skills
  const inSgg = filterOllamaSkills(all, "/Users/bryan/code/sgg/HHS/simpler-grants-protocol", () => false, "/Users/bryan").map((s) => s.name);
  assert.ok(inSgg.includes("dependency-review"));
  assert.ok(inSgg.includes("worktrunk"));

  // Project-local skill inside cwd (or ancestor project-scoped skill from a subdir) is never dropped
  const inTmpApp = filterOllamaSkills(all, "/tmp/my-app", () => false, "/Users/bryan").map((s) => s.name);
  assert.ok(inTmpApp.includes("ship"));
  const ancestorScoped = [
    ...all,
    {
      name: "dependency-review",
      filePath: "/tmp/my-app/.agents/skills/dependency-review/SKILL.md",
      sourceInfo: { scope: "project" },
    },
  ];
  const inSubdir = filterOllamaSkills(ancestorScoped, "/tmp/my-app/packages/ui", () => false, "/Users/bryan").map(
    (s) => s.name,
  );
  assert.ok(inSubdir.includes("dependency-review"));
});

test("isSggCwd and isCodeRepoCwd classify paths cleanly", () => {
  assert.equal(isSggCwd("/Users/bryan/code/sgg"), true);
  assert.equal(isSggCwd("/Users/bryan/code/HHS/simpler-grants-protocol"), true);
  assert.equal(isSggCwd("/Users/bryan/code/dotfiles"), false);

  assert.equal(isCodeRepoCwd("/Users/bryan", () => false), false);
  assert.equal(isCodeRepoCwd("/Users/bryan/second-brain", () => true), false);
  assert.equal(isCodeRepoCwd("/Users/bryan/code/archive/notes/foo", () => false), false);
  assert.equal(isCodeRepoCwd("/Users/bryan/code/notes/foo", () => false), false);
  assert.equal(isCodeRepoCwd("/Users/bryan/code/dotfiles", () => false), true);
  assert.equal(isCodeRepoCwd("/Users/bryan/code/app/notes", () => false), true);
  assert.equal(isCodeRepoCwd("/tmp/app", (p) => p.endsWith("/package.json")), true);
  assert.ok(SGG_ONLY_SKILLS.size > 0 && CODE_REPO_ONLY_SKILLS.size > 0);
});

test("tool_call guard blocks 3rd identical unchanged call, terminates on 4th, allows changing output and steering", async () => {
  const h = await createHarness();
  const c = h.ctx("ollama");
  const call = { toolName: "bash", input: { command: "strings /Applications/Rex.app" } };
  const sameResult = { ...call, content: [{ type: "text", text: "identical" }], isError: false };

  await h.handlers.before_agent_start({ messageType: "user" }, c);
  assert.equal(await h.handlers.tool_call(call, c), undefined);
  await h.handlers.tool_result(sameResult, c);
  assert.equal(await h.handlers.tool_call(call, c), undefined);
  await h.handlers.tool_result(sameResult, c);

  const blocked = await h.handlers.tool_call(call, c);
  assert.equal(blocked?.block, true);
  assert.equal(blocked?.terminate, undefined);
  assert.match(blocked?.reason, /Loop guard/);
  assert.doesNotMatch(blocked?.reason, /codemode/);

  const terminated = await h.handlers.tool_call(call, c);
  assert.equal(terminated?.block, true);
  assert.equal(terminated?.terminate, true);

  // turn_end must NOT inject a dangling custom_message on a terminated turn.
  const repeatedThink =
    "The user is asking about Rex keeping a session around at all times. They mention the core partition of this machine and the tailscale operations session. Let me understand the setup and check the Shortcuts directory and keymap for session-related actions.";
  assert.equal(
    await h.handlers.turn_end(
      {
        outcome: "completed",
        entries: [],
        message: { role: "assistant", content: [{ type: "thinking", thinking: repeatedThink }] },
        toolResults: [{ role: "toolResult" }],
      },
      c,
    ),
    undefined,
  );

  // User steering via input event resets the guard.
  await h.handlers.turn_start({}, c);
  await h.handlers.input({ source: "interactive", text: "try again", streamingBehavior: "steer" }, c);

  // Legitimate workflow where the same command returns changing output never blocks.
  const statusCall = { toolName: "bash", input: { command: "git status" } };
  for (const out of ["unstaged", "staged", "clean", "ahead"]) {
    assert.equal(await h.handlers.tool_call(statusCall, c), undefined);
    await h.handlers.tool_result({ ...statusCall, content: [{ type: "text", text: out }], isError: false }, c);
  }

  // An edit resets the duplicate counter so re-running tests/reads works.
  assert.equal(await h.handlers.tool_call({ toolName: "edit", input: { path: "a.ts" } }, c), undefined);
  assert.equal(await h.handlers.tool_call(call, c), undefined);

  // Nested codemode calls are ignored.
  assert.equal(await h.handlers.tool_call({ ...call, parentToolCallId: "tc1" }, c), undefined);

  // Non-Ollama providers are completely untouched.
  const claude = h.ctx("claude-code");
  for (let i = 0; i < 6; i++) {
    assert.equal(await h.handlers.tool_call(call, claude), undefined);
  }
});

test("turn_end detects verbatim repeated thinking and nudges once per prompt", async () => {
  const h = await createHarness();
  const c = h.ctx("ollama");
  const repeatedThink =
    "The user is asking about Rex keeping a session around at all times. They mention the core partition of this machine and the tailscale operations session. Let me understand the setup and check the Shortcuts directory and keymap for session-related actions.";

  assert.ok(thinkingFingerprint({ role: "assistant", content: [{ type: "thinking", thinking: repeatedThink }] }));

  const turn = () =>
    h.handlers.turn_end(
      {
        outcome: "completed",
        entries: [],
        message: { role: "assistant", content: [{ type: "thinking", thinking: repeatedThink }] },
        toolResults: [{ role: "toolResult" }],
      },
      c,
    );

  await h.handlers.before_agent_start({ messageType: "user" }, c);
  assert.equal(await turn(), undefined);
  assert.equal(await turn(), undefined);
  const nudged = await turn();
  assert.equal(nudged?.entries?.length, 1);
  assert.equal(nudged.entries[0].customType, "ollama-loop-guard");
  assert.equal(nudged.entries[0].display, false);
  assert.equal(await turn(), undefined, "nudges at most once per prompt");

  await h.handlers.before_agent_start({ messageType: "user" }, c);
  assert.equal(await turn(), undefined);

  // Final replies with no tool calls are never nudged.
  for (let i = 0; i < 4; i++) {
    assert.equal(
      await h.handlers.turn_end(
        {
          outcome: "completed",
          entries: [],
          message: { role: "assistant", content: [{ type: "thinking", thinking: repeatedThink }] },
          toolResults: [],
        },
        c,
      ),
      undefined,
    );
  }
});

test("stripPriorTurnThinking removes thinking before latest user turn while keeping active turn thinking", () => {
  const msgs = [
    { role: "user", content: "turn 1" },
    {
      role: "assistant",
      content: [
        { type: "thinking", thinking: "old thought 1" },
        { type: "toolCall", name: "bash", arguments: {} },
      ],
    },
    { role: "toolResult", content: [{ type: "text", text: "ok" }] },
    {
      role: "assistant",
      content: [
        { type: "thinking", thinking: "old thought 2" },
        { type: "text", text: "answer 1" },
      ],
    },
    { role: "user", content: "turn 2" },
    {
      role: "assistant",
      content: [
        { type: "thinking", thinking: "active thought" },
        { type: "toolCall", name: "bash", arguments: {} },
      ],
    },
  ];

  const { messages, changed } = stripPriorTurnThinking(msgs);
  assert.equal(changed, true);
  assert.deepEqual(messages[1].content.map((b: any) => b.type), ["toolCall"]);
  assert.deepEqual(messages[3].content.map((b: any) => b.type), ["text"]);
  assert.deepEqual(messages[5].content.map((b: any) => b.type), ["thinking", "toolCall"]);

  // Single user turn: untouched (preserves 100% prefix cache during active loop).
  const single = stripPriorTurnThinking(msgs.slice(0, 3));
  assert.equal(single.changed, false);
});

test("normalizeToolInputForDedup strips bash comment lines and read-only streak nudges at 12 turns", async () => {
  assert.deepEqual(
    normalizeToolInputForDedup("bash", { command: "# Let me check A\nrex ls" }),
    normalizeToolInputForDedup("bash", { command: "# Let me check B\n  # second comment\nrex ls" }),
  );
  // Pure comment-only command stays intact rather than collapsing to empty string
  assert.deepEqual(
    normalizeToolInputForDedup("bash", { command: "# only a comment" }),
    { command: "# only a comment" },
  );

  const h = await createHarness();
  const c = h.ctx("ollama");
  await h.handlers.before_agent_start({ messageType: "user" }, c);

  // Comment-padded repeats still trigger the 3rd-call block.
  for (let i = 1; i <= 2; i++) {
    const call = { toolName: "bash", input: { command: `# try ${i}\nrex hosts` } };
    assert.equal(await h.handlers.tool_call(call, c), undefined);
    await h.handlers.tool_result({ ...call, content: [{ type: "text", text: "same" }], isError: false }, c);
  }
  const blocked = await h.handlers.tool_call(
    { toolName: "bash", input: { command: "# try 3\nrex hosts" } },
    c,
  );
  assert.equal(blocked?.block, true);

  // 12 consecutive read-only tool turns trigger a single synthesize nudge;
  // 16 turns blocks further read-only calls (forcing an answer), 18 terminates,
  // while edit/write still succeeds and resets the counter.
  await h.handlers.before_agent_start({ messageType: "user" }, c);
  let nudgedAt = -1;
  for (let i = 1; i <= 16; i++) {
    await h.handlers.turn_start({}, c);
    assert.equal(await h.handlers.tool_call({ toolName: "bash", input: { command: `cmd ${i}` } }, c), undefined);
    const res = await h.handlers.turn_end(
      {
        outcome: "completed",
        entries: [],
        message: { role: "assistant", content: [{ type: "toolCall", name: "bash", arguments: { command: `cmd ${i}` } }] },
        toolResults: [{ role: "toolResult" }],
      },
      c,
    );
    if (res) {
      assert.equal(nudgedAt, -1, "should nudge only once per read-only streak");
      nudgedAt = i;
      assert.match(res.entries[0].content, /12 consecutive read-only tool turns/);
    }
  }
  assert.equal(nudgedAt, 12);

  // Turn 17: read-only call is blocked (terminate omitted so model writes its answer)
  await h.handlers.turn_start({}, c);
  const capped = await h.handlers.tool_call({ toolName: "bash", input: { command: "cmd 17" } }, c);
  assert.equal(capped?.block, true);
  assert.equal(capped?.terminate, undefined);
  assert.match(capped?.reason, /Read-only turn budget reached/);
  await h.handlers.turn_end(
    { outcome: "completed", entries: [], message: { role: "assistant", content: [] }, toolResults: [{ role: "toolResult" }] },
    c,
  );
  // Turn 18: still blocked without terminate
  await h.handlers.turn_start({}, c);
  const capped2 = await h.handlers.tool_call({ toolName: "bash", input: { command: "cmd 18" } }, c);
  assert.equal(capped2?.block, true);
  assert.equal(capped2?.terminate, undefined);
  await h.handlers.turn_end(
    { outcome: "completed", entries: [], message: { role: "assistant", content: [] }, toolResults: [{ role: "toolResult" }] },
    c,
  );
  // Turn 19 (readOnlyToolTurns === 18): terminates cleanly
  await h.handlers.turn_start({}, c);
  const term = await h.handlers.tool_call({ toolName: "bash", input: { command: "cmd 19" } }, c);
  assert.equal(term?.block, true);
  assert.equal(term?.terminate, true);

  // Mutating edit is never blocked by the read-only cap and resets the streak
  await h.handlers.turn_start({}, c);
  assert.equal(await h.handlers.tool_call({ toolName: "edit", input: { path: "x.ts" } }, c), undefined);
  assert.equal(await h.handlers.tool_call({ toolName: "bash", input: { command: "cmd after edit" } }, c), undefined);
});

test("stableStringify normalizes key order and safely handles edge-case values", () => {
  assert.equal(stableStringify({ b: 2, a: 1 }), stableStringify({ a: 1, b: 2 }));
  assert.equal(stableStringify({ command: "ls", timeout: undefined }), stableStringify({ command: "ls" }));
  assert.equal(stableStringify([1, undefined, 2]), "[1,null,2]");
  assert.equal(stableStringify(undefined), "undefined");
  assert.equal(stableStringify(42n), '"42"');
  assert.notEqual(stableStringify(new Date("2026-01-01T00:00:00Z")), "{}");
  assert.notEqual(stableStringify(/abc/gi), "{}");
  const circular: Record<string, unknown> = { a: 1 };
  circular.self = circular;
  assert.equal(stableStringify(circular), '{"a":1,"self":"[Circular]"}');
});
