-- Rex server configuration (~/.config/rex/init.lua via stowed ~/.config).
-- Antigravity CLI (agy) does not emit OSC 7577 natively yet: agy-rex-hook.ts
-- reports OSC 7577 on SessionStart and PreInvocation, and `detect = true`
-- keeps resumed-but-idle `agy --conversation <uuid>` panes resumable across
-- subsequent restarts.
rex.set("resume.trust.agy", {
  command = { "agy", { "--conversation", "--resume", "-r" }, rex.match.uuid },
  except = {
    "acp",
    "agent",
    "agents",
    "agentview",
    "changelog",
    "conversations",
    "help",
    "install",
    "login",
    "logout",
    "mcp",
    "mic-serve",
    "models",
    "plugin",
    "plugins",
    "remote-control",
    "server",
    "update",
    "usage",
  },
  flags = {
    -- Session-shaping flags kept on resume:
    ["--add-dir"] = { "keep", values = 1 },
    ["--agent"] = { "keep", values = 1 },
    ["--dangerously-skip-permissions"] = "keep",
    ["--effort"] = { "keep", values = 1 },
    ["--mode"] = { "keep", values = 1 },
    ["--model"] = { "keep", values = 1 },
    ["--no-server"] = "keep",
    ["--project"] = { "keep", values = 1 },
    ["--remote-agent"] = "keep",
    ["--remote-control"] = "keep",
    ["--sandbox"] = "keep",
    ["--server"] = "keep",
    ["--settings"] = { "keep", values = 1 },
    -- Session-picking and one-shot prompt flags dropped on resume:
    ["--conversation"] = { "drop", values = 1 },
    ["--resume"] = { "drop", values = 1 },
    ["-r"] = { "drop", values = 1 },
    ["-c"] = "drop",
    ["--continue"] = "drop",
    ["-i"] = { "drop", values = 1 },
    ["--prompt-interactive"] = { "drop", values = 1 },
    ["--new-project"] = "drop",
    ["--log-file"] = { "drop", values = 1 },
    -- Print / non-interactive flags (-p, --print, --prompt, --output-format, etc.)
    -- are omitted so Rex refuses to resume one-shot runs.
  },
  detect = true,
})
