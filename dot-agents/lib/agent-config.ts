// Load and validate dot-agents/agent-config.json, the one place that names harnesses, models and
// providers. Mirrors dot-agents/lib/agent_config.py: the file is found beside this module's real
// directory (so a symlinked copy still finds it) unless AGENT_CONFIG_PATH or an explicit path names
// another, and a missing or malformed file throws. There is no built-in fallback.
import { readFileSync, realpathSync } from "node:fs";
import { homedir } from "node:os";
import { dirname, join, resolve } from "node:path";
import { fileURLToPath } from "node:url";

export const SCHEMA_VERSION = 1;
export const HARNESSES = ["agy", "pi", "hermes", "claude", "opencode"] as const;
export const SURFACES = ["rex", "headless"] as const;
export const ENV_VAR = "AGENT_CONFIG_PATH";
const REVIEWER_KEYS = ["harness", "surface", "model", "thinking", "mode", "model_match", "requires_claude_capacity"];

export type Harness = (typeof HARNESSES)[number];
export type Surface = (typeof SURFACES)[number];
type Env = Record<string, string | undefined>;

export interface ImplementerConfig {
	harness: Harness;
	model: string;
	thinking: string;
	requires_claude_capacity: boolean;
}

export interface ReviewerConfig {
	harness: Harness;
	surface: Surface;
	model: string;
	thinking: string;
	model_match: string;
	requires_claude_capacity: boolean;
	mode?: string;
}

export interface NamerConfig {
	provider: string;
	url: string;
	model: string;
}

export interface ClassifierConfig {
	provider: string;
	model: string;
}

export interface AgentConfig {
	schema_version: 1;
	primary_harness: Harness;
	roles: {
		implementer: ImplementerConfig;
		reviewers: Record<string, ReviewerConfig>;
		namer: NamerConfig;
		classifier: ClassifierConfig;
	};
}

// Expand a leading ~ from env's HOME, as agent_config.py does, then make the path absolute.
function expandHome(path: string, env: Env): string {
	if (path === "~" || path.startsWith("~/")) path = (env.HOME || homedir()) + path.slice(1);
	return resolve(path);
}

export function defaultConfigPath(env: Env = process.env): string {
	const override = env[ENV_VAR];
	if (override) return expandHome(override, env);
	return join(dirname(dirname(realpathSync(fileURLToPath(import.meta.url)))), "agent-config.json");
}

function object(value: unknown, where: string): Record<string, unknown> {
	if (typeof value !== "object" || value === null || Array.isArray(value)) {
		throw new Error(`${where} must be an object`);
	}
	return value as Record<string, unknown>;
}

function string(obj: Record<string, unknown>, key: string, where: string): void {
	const value = obj[key];
	if (typeof value !== "string" || value.trim() === "") {
		throw new Error(`${where}.${key} must be a non-empty string`);
	}
}

function bool(obj: Record<string, unknown>, key: string, where: string): void {
	if (typeof obj[key] !== "boolean") throw new Error(`${where}.${key} must be true or false`);
}

function oneOf(obj: Record<string, unknown>, key: string, where: string, allowed: readonly string[]): void {
	const value = obj[key];
	if (typeof value !== "string" || !allowed.includes(value)) {
		throw new Error(`${where}.${key} must be one of ${allowed.join(", ")}; got ${JSON.stringify(value)}`);
	}
}

function keys(obj: Record<string, unknown>, allowed: readonly string[], where: string): void {
	const unknown = Object.keys(obj).filter((key) => !allowed.includes(key)).sort();
	if (unknown.length > 0) throw new Error(`${where} has unknown keys: ${unknown.join(", ")}`);
}

/** Throw unless config has the agent-config.json shape; return it typed. */
export function validateAgentConfig(config: unknown): AgentConfig {
	const root = object(config, "agent config");
	keys(root, ["schema_version", "primary_harness", "roles"], "agent config");
	if (root.schema_version !== SCHEMA_VERSION) {
		throw new Error(`schema_version must be ${SCHEMA_VERSION}; got ${JSON.stringify(root.schema_version)}`);
	}
	oneOf(root, "primary_harness", "agent config", HARNESSES);
	const roles = object(root.roles, "roles");
	keys(roles, ["implementer", "reviewers", "namer", "classifier"], "roles");

	const implementer = object(roles.implementer, "roles.implementer");
	keys(implementer, ["harness", "model", "thinking", "requires_claude_capacity"], "roles.implementer");
	oneOf(implementer, "harness", "roles.implementer", HARNESSES);
	string(implementer, "model", "roles.implementer");
	string(implementer, "thinking", "roles.implementer");
	bool(implementer, "requires_claude_capacity", "roles.implementer");

	const reviewers = object(roles.reviewers, "roles.reviewers");
	if (Object.keys(reviewers).length === 0) throw new Error("roles.reviewers must name at least one reviewer");
	for (const [name, value] of Object.entries(reviewers)) {
		if (name.trim() === "") {
			throw new Error(`roles.reviewers names must be non-empty strings; got ${JSON.stringify(name)}`);
		}
		const where = `roles.reviewers.${name}`;
		const reviewer = object(value, where);
		keys(reviewer, REVIEWER_KEYS, where);
		oneOf(reviewer, "harness", where, HARNESSES);
		oneOf(reviewer, "surface", where, SURFACES);
		string(reviewer, "model", where);
		string(reviewer, "thinking", where);
		string(reviewer, "model_match", where);
		bool(reviewer, "requires_claude_capacity", where);
		if (reviewer.mode !== undefined) string(reviewer, "mode", where);
	}

	const namer = object(roles.namer, "roles.namer");
	keys(namer, ["provider", "url", "model"], "roles.namer");
	for (const key of ["provider", "url", "model"]) string(namer, key, "roles.namer");

	const classifier = object(roles.classifier, "roles.classifier");
	keys(classifier, ["provider", "model"], "roles.classifier");
	for (const key of ["provider", "model"]) string(classifier, key, "roles.classifier");
	return root as unknown as AgentConfig;
}

export function loadAgentConfig(path?: string, env: Env = process.env): AgentConfig {
	const configPath = path !== undefined ? expandHome(path, env) : defaultConfigPath(env);
	let text: string;
	try {
		text = new TextDecoder("utf-8", { fatal: true, ignoreBOM: true }).decode(readFileSync(configPath));
	} catch (error) {
		const code = (error as NodeJS.ErrnoException).code;
		if (code === "ENOENT") throw new Error(`agent config not found: ${configPath}`);
		throw new Error(`agent config unreadable: ${configPath}: ${(error as Error).message}`);
	}
	let parsed: unknown;
	try {
		parsed = JSON.parse(text);
	} catch (error) {
		throw new Error(`agent config is not valid JSON: ${configPath}: ${(error as Error).message}`);
	}
	try {
		return validateAgentConfig(parsed);
	} catch (error) {
		throw new Error(`${configPath}: ${(error as Error).message}`);
	}
}

function configOf(config: AgentConfig | undefined, env: Env): AgentConfig {
	return config === undefined ? loadAgentConfig(undefined, env) : validateAgentConfig(config);
}

export function getPrimaryHarness(config?: AgentConfig, env: Env = process.env): Harness {
	return configOf(config, env).primary_harness;
}

export function getReviewers(config?: AgentConfig, env: Env = process.env): Record<string, ReviewerConfig> {
	return configOf(config, env).roles.reviewers;
}

export function getImplementer(config?: AgentConfig, env: Env = process.env): ImplementerConfig {
	return configOf(config, env).roles.implementer;
}

export function getNamer(config?: AgentConfig, env: Env = process.env): NamerConfig {
	return configOf(config, env).roles.namer;
}

export function getClassifier(config?: AgentConfig, env: Env = process.env): ClassifierConfig {
	return configOf(config, env).roles.classifier;
}
