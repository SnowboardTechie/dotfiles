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

type ModelOverride = {
  name: string;
  contextWindow: number;
  maxTokens: number;
  input?: Array<"text" | "image">;
  thinkingLevelMap?: Record<string, string | null>;
};

const COMPAT = {
  supportsDeveloperRole: false,
  supportsReasoningEffort: false,
};

const MODEL_OVERRIDES = new Map<string, ModelOverride>([
  [
    "qwen4-35b-a3b-obliterated:mxfp8",
    {
      name: "Qwen4 35B-A3B Obliterated MXFP8",
      contextWindow: 1048576,
      maxTokens: 16384,
      input: ["text", "image"],
      thinkingLevelMap: QWEN4_THINKING_LEVELS,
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
    },
  ],
]);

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

export default async function ollamaModels(pi: ExtensionAPI) {
  const discovered = await discoverModelIds();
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
    compat: COMPAT,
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
          : { reasoning: false }),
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
}
