import { createHash } from "node:crypto";
import { existsSync } from "node:fs";
import { homedir } from "node:os";
import { dirname, join, resolve } from "node:path";
import type { ExtensionAPI } from "@earendil-works/pi-coding-agent";

const BASE_URL = "http://100.121.238.48:11434/v1";
const DISCOVERY_TIMEOUT_MS = 1000;
const DEFAULT_CONTEXT_WINDOW = 1048576;
const DEFAULT_MAX_TOKENS = 16384;

const QWEN4_THINKING_LEVELS = {
  off: "none",
  minimal: "low",
  low: "low",
  medium: "medium",
  high: "high",
  xhigh: "xhigh",
  max: "max",
};

// Qwen4 sampling tuned to prevent both intra-turn thinking spirals (low temp /
// zero penalty) and cross-turn verbatim copy lock-in. Non-OpenAI parameters
// (min_p: 0, top_k: 20) live in the Ollama Modelfile.
export const QWEN4_SAMPLING_PARAMS = {
  temperature: 1.0,
  top_p: 0.95,
  presence_penalty: 0.3,
};

export const QWEN4_SAMPLING_BY_THINKING = {
  off: {
    temperature: 0.7,
    top_p: 0.8,
    presence_penalty: 1.2,
  },
};

type ModelOverride = {
  name: string;
  contextWindow: number;
  maxTokens: number;
  input?: Array<"text" | "image">;
  thinkingLevelMap?: Record<string, string | null>;
  samplingParams?: Record<string, unknown>;
  samplingParamsByThinkingLevel?: Record<string, Record<string, unknown>>;
};

const COMPAT = {
  supportsDeveloperRole: false,
  supportsReasoningEffort: false,
};

export const MODEL_OVERRIDES = new Map<string, ModelOverride>([
  [
    "qwen4-35b-a3b-obliterated:mxfp8",
    {
      name: "Qwen4 35B-A3B Obliterated MXFP8",
      contextWindow: 1048576,
      maxTokens: 16384,
      input: ["text", "image"],
      thinkingLevelMap: QWEN4_THINKING_LEVELS,
      samplingParams: QWEN4_SAMPLING_PARAMS,
      samplingParamsByThinkingLevel: QWEN4_SAMPLING_BY_THINKING,
    },
  ],
  [
    "ilsa/qwen4-35b-a3b-mxfp8:latest",
    {
      name: "Qwen4 35B-A3B MXFP8 (Stock)",
      contextWindow: 1048576,
      maxTokens: 16384,
      input: ["text", "image"],
      thinkingLevelMap: QWEN4_THINKING_LEVELS,
      samplingParams: QWEN4_SAMPLING_PARAMS,
      samplingParamsByThinkingLevel: QWEN4_SAMPLING_BY_THINKING,
    },
  ],
]);

// SGG/CommonGrants-only skills that add prompt noise for small local models
// when working outside those repositories. Explicit /skill:<name> still works.
export const SGG_ONLY_SKILLS = new Set([
  "catalog-review",
  "conforming-tech-specs",
  "dependency-review",
  "dependency-triage",
  "dx-preview",
  "dx-target",
  "pre-review-cleanup",
  "sprint-deliverable-update",
  "sync-hold-branch",
  "technical-demo-preparation",
]);

// Code/PR-workflow skills excluded on Ollama outside code repositories (e.g. ~
// or personal Markdown vaults) so tools and relevant skills are not buried.
export const CODE_REPO_ONLY_SKILLS = new Set([
  "adr-and-spec-coach",
  "black-box-verification",
  "code-review",
  "codebase-design",
  "coding-agent-handoff-supervision",
  "domain-modeling",
  "issue-create",
  "issue-plan",
  "issue-work",
  "loop-issue",
  "manual-merge",
  "multiagent-pr-review",
  "pr-self-review",
  "prototype",
  "proven-cores",
  "session-handoff",
  "ship",
  "skill-retrospective",
  "tdd",
  "teammate-pr-review",
  "update-pr-description",
  "wizard",
  "worktrunk",
  "writing-for-agents",
]);

const CODE_PROJECT_MARKERS = [
  "package.json",
  "Cargo.toml",
  "pyproject.toml",
  "go.mod",
  "flake.nix",
  "Makefile",
  "tsconfig.json",
];

export function isSggCwd(cwd: string): boolean {
  return /(?:^|\/)(?:sgg|simpler-grants-[^/]*|common-grants[^/]*|cg-[^/]*)(?:\/|$)/i.test(cwd);
}

export function isCodeRepoCwd(
  cwd: string,
  hasFile: (p: string) => boolean = existsSync,
): boolean {
  if (!cwd) return false;
  if (isSggCwd(cwd)) return true;
  // Personal Markdown vaults and retained note snapshots are non-code even when
  // Git-backed; a `notes/` subdirectory inside an actual code repo stays code.
  if (/(?:^|\/)(?:second-brain|code\/(?:archive\/)?notes)(?:\/|$)/i.test(cwd)) return false;
  if (/(?:^|\/)(?:code|src|repos|projects|worktrees)(?:\/|$)/i.test(cwd)) return true;
  if (/(?:^|\/)notes(?:\/|$)/i.test(cwd)) return false;
  let dir = resolve(cwd);
  for (let depth = 0; depth < 6; depth++) {
    if (CODE_PROJECT_MARKERS.some((marker) => hasFile(join(dir, marker)))) return true;
    const parent = dirname(dir);
    if (parent === dir) break;
    dir = parent;
  }
  return false;
}

function isUserGlobalSkillPath(filePath: string, homeDir: string): boolean {
  const normalizedFile = resolve(filePath);
  const normalizedHome = resolve(homeDir);
  return (
    normalizedFile.startsWith(`${normalizedHome}/.pi/`) ||
    normalizedFile.startsWith(`${normalizedHome}/.agents/`) ||
    normalizedFile.startsWith(`${normalizedHome}/.local/share/`)
  );
}

export function filterOllamaSkills<
  T extends { name: string; filePath?: string; sourceInfo?: { scope?: string } },
>(
  skills: T[],
  cwd: string,
  hasFile: (p: string) => boolean = existsSync,
  homeDir: string = homedir(),
): T[] {
  const inSgg = isSggCwd(cwd);
  const inCode = inSgg || isCodeRepoCwd(cwd, hasFile);
  const normalizedCwd = cwd ? resolve(cwd) : "";
  const normalizedHome = resolve(homeDir);

  return skills.filter((skill) => {
    // Never filter project-local skills discovered under a non-home cwd (or
    // ancestor project dirs reported with project scope), while still filtering
    // global ~/.pi / ~/.agents skills even when started from ~.
    if (skill.filePath && !isUserGlobalSkillPath(skill.filePath, normalizedHome)) {
      if (skill.sourceInfo?.scope === "project") return true;
      if (normalizedCwd && normalizedCwd !== normalizedHome) {
        const normalizedFile = resolve(skill.filePath);
        if (normalizedFile.startsWith(`${normalizedCwd}/`)) return true;
      }
    }
    if (!inSgg && SGG_ONLY_SKILLS.has(skill.name)) return false;
    if (!inCode && CODE_REPO_ONLY_SKILLS.has(skill.name)) return false;
    return true;
  });
}

function serializeStable(value: unknown, seen: WeakSet<object>): string {
  if (value === null) return "null";
  const t = typeof value;
  if (t === "undefined") return "undefined";
  if (t === "bigint") return JSON.stringify(value.toString());
  if (t === "boolean" || t === "number" || t === "string") return JSON.stringify(value);
  if (t === "function" || t === "symbol") return "undefined";

  if (typeof (value as { toJSON?: unknown }).toJSON === "function") {
    try {
      const converted = (value as { toJSON: () => unknown }).toJSON();
      if (converted !== value) return serializeStable(converted, seen);
    } catch {
      return '"[Unserializable]"';
    }
  }

  const obj = value as object;
  if (seen.has(obj)) return '"[Circular]"';
  seen.add(obj);
  try {
    if (Array.isArray(obj)) {
      const items = obj.map((item) => {
        const serialized = serializeStable(item, seen);
        return serialized === "undefined" ? "null" : serialized;
      });
      return `[${items.join(",")}]`;
    }
    if (obj instanceof RegExp) return JSON.stringify(obj.toString());
    if (obj instanceof Map) {
      return `Map(${serializeStable([...obj.entries()], seen)})`;
    }
    if (obj instanceof Set) {
      return `Set(${serializeStable([...obj.values()], seen)})`;
    }
    const record = obj as Record<string, unknown>;
    const entries: string[] = [];
    for (const key of Object.keys(record).sort()) {
      const serialized = serializeStable(record[key], seen);
      if (serialized !== "undefined") {
        entries.push(`${JSON.stringify(key)}:${serialized}`);
      }
    }
    return `{${entries.join(",")}}`;
  } finally {
    seen.delete(obj);
  }
}

export function stableStringify(value: unknown): string {
  return serializeStable(value, new WeakSet());
}

export function normalizeToolInputForDedup(toolName: string, input: unknown): unknown {
  if (
    toolName === "bash" &&
    input &&
    typeof input === "object" &&
    !Array.isArray(input) &&
    typeof (input as Record<string, unknown>).command === "string"
  ) {
    // Strip pure `# comment` lines so comment-padded scratchpads on identical
    // shell commands still count as duplicates.
    const rawCmd = (input as Record<string, unknown>).command as string;
    const stripped = rawCmd
      .split(/\r?\n/)
      .filter((line) => !/^\s*#/.test(line))
      .join("\n")
      .trim();
    if (stripped.length > 0) {
      return { ...(input as Record<string, unknown>), command: stripped };
    }
  }
  return input;
}

export function toolResultHash(content: unknown, isError: boolean): string {
  const text = Array.isArray(content)
    ? content
        .map((block: any) =>
          block?.type === "text" && typeof block.text === "string"
            ? block.text
            : block?.type === "image"
              ? `[image:${block.mimeType ?? ""}:${String(block.data ?? "").length}]`
              : "",
        )
        .join("\n")
    : typeof content === "string"
      ? content
      : "";
  return createHash("sha256").update(`${isError ? "1" : "0"}\0${text}`).digest("hex");
}

export function thinkingFingerprint(message: any): string | null {
  if (!message || message.role !== "assistant" || !Array.isArray(message.content)) return null;
  const raw = message.content
    .filter((b: any) => b?.type === "thinking" && typeof b.thinking === "string")
    .map((b: any) => b.thinking)
    .join(" ")
    .trim()
    .replace(/\s+/g, " ");
  if (raw.length < 160) return null;
  return raw.slice(0, 240);
}

/**
 * Drop thinking blocks from assistant messages strictly before the latest user
 * turn. Keeps active interleaved thinking and KV prefix caching intact during a
 * tool-call turn while preventing old thinking traces from polluting later turns.
 */
export function stripPriorTurnThinking(messages: any[]): { messages: any[]; changed: boolean } {
  let lastUserIdx = -1;
  for (let i = messages.length - 1; i >= 0; i--) {
    if (messages[i]?.role === "user") {
      lastUserIdx = i;
      break;
    }
  }
  if (lastUserIdx <= 0) return { messages, changed: false };

  let changed = false;
  const next = messages.map((msg, idx) => {
    if (idx >= lastUserIdx || msg?.role !== "assistant" || !Array.isArray(msg.content)) {
      return msg;
    }
    const hasThinking = msg.content.some((b: any) => b?.type === "thinking");
    if (!hasThinking) return msg;
    const kept = msg.content.filter((b: any) => b?.type !== "thinking");
    if (kept.length === 0) return msg;
    changed = true;
    return { ...msg, content: kept };
  });
  return { messages: next, changed };
}

const MUTATING_TOOLS = new Set(["edit", "write"]);
const BLOCK_AT_REPEAT = 3;
const TERMINATE_AT_REPEAT = 4;
const NUDGE_THINK_AT_REPEAT = 3;
const NUDGE_READONLY_TURNS = 12;
const BLOCK_READONLY_TURNS = 16;
const TERMINATE_READONLY_TURNS = 18;

async function discoverModelIds(): Promise<string[]> {
  try {
    const response = await fetch(`${BASE_URL}/models`, {
      signal: AbortSignal.timeout(DISCOVERY_TIMEOUT_MS),
    });
    if (!response.ok) return [];

    const payload = (await response.json()) as {
      data?: Array<{ id?: unknown }>;
    };
    return [
      ...new Set(
        (Array.isArray(payload.data) ? payload.data : [])
          .map((model) => model.id)
          .filter((id): id is string => typeof id === "string" && id.length > 0),
      ),
    ];
  } catch {
    return [];
  }
}

export default async function ollamaModels(
  pi: ExtensionAPI,
  options: { discover?: () => Promise<string[]>; hasFile?: (p: string) => boolean } = {},
) {
  const discover = options.discover ?? discoverModelIds;
  const hasFile = options.hasFile ?? existsSync;
  const discovered = await discover();
  const discoveredSet = new Set(discovered);
  const modelIds = discovered.length > 0
    ? [
        ...[...MODEL_OVERRIDES.keys()].filter((id) => discoveredSet.has(id)),
        ...discovered.filter((id) => !MODEL_OVERRIDES.has(id)),
      ]
    : [...MODEL_OVERRIDES.keys()];

  pi.registerProvider("ollama", {
    name: "Studio Ollama (Tailscale)",
    baseUrl: BASE_URL,
    apiKey: "ollama",
    api: "openai-completions",
    models: modelIds.map((id) => {
      const override = MODEL_OVERRIDES.get(id);
      return {
        id,
        name: override?.name ?? id,
        ...(override?.thinkingLevelMap
          ? {
              reasoning: true,
              thinkingLevelMap: override.thinkingLevelMap,
              compat: { ...COMPAT, supportsReasoningEffort: true },
            }
          : { reasoning: false, compat: COMPAT }),
        ...(override?.samplingParams ? { samplingParams: override.samplingParams } : {}),
        ...(override?.samplingParamsByThinkingLevel
          ? { samplingParamsByThinkingLevel: override.samplingParamsByThinkingLevel }
          : {}),
        input: override?.input ?? (["text"] as ["text"]),
        contextWindow: override?.contextWindow ?? DEFAULT_CONTEXT_WINDOW,
        maxTokens: override?.maxTokens ?? DEFAULT_MAX_TOKENS,
        cost: {
          input: 0,
          output: 0,
          cacheRead: 0,
          cacheWrite: 0,
        },
      };
    }),
  });

  // Per-prompt loop guard state (scoped strictly to provider === "ollama").
  let toolRepeatState = new Map<string, { attempts: number; lastResultHash: string | null }>();
  let thinkingCounts = new Map<string, number>();
  let nudgedThinking = false;
  let notifiedToolBlock = false;
  let terminatedTurn = false;
  let readOnlyToolTurns = 0;
  let nudgedReadOnlyStreak = false;
  let notifiedReadOnlyCap = false;
  let mutatedThisTurn = false;

  const resetGuard = () => {
    toolRepeatState = new Map();
    thinkingCounts = new Map();
    nudgedThinking = false;
    notifiedToolBlock = false;
    terminatedTurn = false;
    readOnlyToolTurns = 0;
    nudgedReadOnlyStreak = false;
    notifiedReadOnlyCap = false;
    mutatedThisTurn = false;
  };

  pi.on("session_start", async () => resetGuard());
  pi.on("model_select", async () => resetGuard());
  pi.on("turn_start", async () => {
    terminatedTurn = false;
    mutatedThisTurn = false;
  });
  pi.on("input", async (event: any) => {
    if (event?.source !== "extension") resetGuard();
  });

  pi.on("before_agent_start", async (event: any, ctx: any) => {
    if (event.messageType === "user") resetGuard();
    if (ctx.model?.provider !== "ollama") return;

    const opts = event.systemPromptOptions;
    if (opts && Array.isArray(opts.skills) && opts.skills.length > 0) {
      const cwd = typeof opts.cwd === "string" ? opts.cwd : ctx.cwd ?? "";
      opts.skills = filterOllamaSkills(opts.skills, cwd, hasFile);
    }
  });

  pi.on("context", async (event: any, ctx: any) => {
    if (ctx.model?.provider !== "ollama") return;
    if (!Array.isArray(event.messages)) return;
    const { messages, changed } = stripPriorTurnThinking(event.messages);
    if (changed) return { messages };
  });

  pi.on("tool_call", async (event: any, ctx: any) => {
    if (ctx.model?.provider !== "ollama") return;
    if (event.parentToolCallId) return;

    if (MUTATING_TOOLS.has(event.toolName)) {
      toolRepeatState.clear();
      readOnlyToolTurns = 0;
      nudgedReadOnlyStreak = false;
      notifiedReadOnlyCap = false;
      mutatedThisTurn = true;
      return;
    }

    if (readOnlyToolTurns >= TERMINATE_READONLY_TURNS) {
      terminatedTurn = true;
      if (ctx.hasUI) {
        ctx.ui.notify(
          `Ollama loop guard stopped after ${readOnlyToolTurns} read-only turns`,
          "warning",
        );
      }
      return {
        block: true,
        reason: `Loop guard stopped after ${readOnlyToolTurns} consecutive read-only tool turns without answering.`,
        terminate: true,
      };
    }

    if (readOnlyToolTurns >= BLOCK_READONLY_TURNS) {
      if (ctx.hasUI && !notifiedReadOnlyCap) {
        notifiedReadOnlyCap = true;
        ctx.ui.notify(
          `Ollama loop guard reached ${readOnlyToolTurns} read-only turns; forcing synthesis`,
          "warning",
        );
      }
      return {
        block: true,
        reason: `Read-only turn budget reached (${readOnlyToolTurns} consecutive read-only turns without editing files or answering). Stop calling tools and answer the user directly now using what you already found.`,
      };
    }

    const dedupInput = normalizeToolInputForDedup(event.toolName, event.input);
    const key = `${event.toolName}:${stableStringify(dedupInput)}`;
    const state = toolRepeatState.get(key) ?? { attempts: 0, lastResultHash: null };
    const count = state.attempts + 1;
    state.attempts = count;
    toolRepeatState.set(key, state);

    if (count >= TERMINATE_AT_REPEAT) {
      terminatedTurn = true;
      if (ctx.hasUI) {
        ctx.ui.notify(
          `Ollama loop guard stopped repeated ${event.toolName} calls (${count}x)`,
          "warning",
        );
      }
      return {
        block: true,
        reason: `Loop guard stopped repeated identical ${event.toolName} call (${count}x with unchanged output).`,
        terminate: true,
      };
    }

    if (count >= BLOCK_AT_REPEAT) {
      if (ctx.hasUI && !notifiedToolBlock) {
        notifiedToolBlock = true;
        ctx.ui.notify(
          `Ollama loop guard blocked repeated ${event.toolName} call (${count}x)`,
          "warning",
        );
      }
      return {
        block: true,
        reason: `Loop guard: you already ran this exact ${event.toolName} call with identical arguments and got the same output above. Do not repeat it — try a different tool or approach, or answer the user directly with what you have.`,
      };
    }
  });

  pi.on("tool_result", async (event: any, ctx: any) => {
    if (ctx.model?.provider !== "ollama") return;
    if (event.parentToolCallId || MUTATING_TOOLS.has(event.toolName)) return;

    const dedupInput = normalizeToolInputForDedup(event.toolName, event.input);
    const key = `${event.toolName}:${stableStringify(dedupInput)}`;
    const state = toolRepeatState.get(key);
    if (!state) return;

    const hash = toolResultHash(event.content, Boolean(event.isError));
    // If an identical call produced different output (e.g. git status after a
    // shell command changed state), it is making progress rather than looping.
    if (state.lastResultHash !== null && state.lastResultHash !== hash) {
      state.attempts = 1;
    }
    state.lastResultHash = hash;
  });

  pi.on("turn_end", async (event: any, ctx: any) => {
    if (ctx.model?.provider !== "ollama") return;
    if (terminatedTurn) return;
    if (event.outcome !== "completed") return;
    if (!Array.isArray(event.toolResults) || event.toolResults.length === 0) return;

    if (!mutatedThisTurn) {
      readOnlyToolTurns += 1;
    }

    const fp = thinkingFingerprint(event.message);
    if (fp) {
      const count = (thinkingCounts.get(fp) ?? 0) + 1;
      thinkingCounts.set(fp, count);

      if (count >= NUDGE_THINK_AT_REPEAT && !nudgedThinking) {
        nudgedThinking = true;
        if (ctx.hasUI) {
          ctx.ui.notify("Ollama loop guard: detected repeated reasoning, steering out of loop", "warning");
        }
        return {
          entries: [
            ...(event.entries ?? []),
            {
              type: "custom_message",
              customType: "ollama-loop-guard",
              content:
                "You are repeating the exact same reasoning block from earlier turns. Stop restating the prompt and stop repeating previous checks. Either take a completely different approach or give your final answer now.",
              display: false,
            },
          ],
        };
      }
    }

    if (!mutatedThisTurn && readOnlyToolTurns >= NUDGE_READONLY_TURNS && !nudgedReadOnlyStreak) {
      nudgedReadOnlyStreak = true;
      if (ctx.hasUI) {
        ctx.ui.notify(
          `Ollama loop guard: ${readOnlyToolTurns} read-only turns; nudging to synthesize answer`,
          "warning",
        );
      }
      return {
        entries: [
          ...(event.entries ?? []),
          {
            type: "custom_message",
            customType: "ollama-loop-guard",
            content: `You have run ${readOnlyToolTurns} consecutive read-only tool turns without answering. Stop exploring and synthesize your final answer now from what you already found.`,
            display: false,
          },
        ],
      };
    }
  });
}
