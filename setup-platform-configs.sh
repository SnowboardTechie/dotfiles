#!/usr/bin/env bash
# Platform-specific dotfile configuration setup
# This script handles platform-specific overrides for dotfiles managed with stow

set -e

# Detect platform
if [[ "$OSTYPE" == "darwin"* ]]; then
    PLATFORM="macos"
elif [[ "$OSTYPE" == "linux-gnu"* ]]; then
    PLATFORM="linux"
else
    echo "Unknown platform: $OSTYPE"
    exit 1
fi

echo "Detected platform: $PLATFORM"

GNARBOX_PROFILE=false
if [[ "$PLATFORM" == "linux" && "$(hostname -s)" == "gnarbox" ]]; then
    GNARBOX_PROFILE=true
fi

REPO_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"

resolve_path() {
    perl -MCwd -le 'print Cwd::abs_path($ARGV[0])' "$1"
}

# Retired tmux links from earlier stow deployments
echo ""
echo "Removing retired tmux links..."

remove_retired_tmux_link() {
    local link_path="$1"
    local link_target

    [[ -L "$link_path" ]] || return 0
    link_target=$(readlink "$link_path")
    case "$link_target" in
        *dotfiles*/dot-tmux.conf|*dotfiles*/dot-tmux|*dotfiles*/dot-tmux/*)
            rm "$link_path"
            echo "  Removed $link_path"
            ;;
        *)
            echo "  WARNING: $link_path is foreign (this repository did not make it), skipping"
            ;;
    esac
}

remove_retired_tmux_link "$HOME/.tmux.conf"
for retired_path in \
    "$HOME/.tmux/claude-status.sh" \
    "$HOME/.tmux/claude-usage.sh" \
    "$HOME/.tmux/code-editor.sh" \
    "$HOME/.tmux/pair-agents.sh" \
    "$HOME/.tmux/second-brain.sh" \
    "$HOME/.tmux/token-usage-cost.py" \
    "$HOME/.tmux/plugins" \
    "$HOME/.tmux"; do
    remove_retired_tmux_link "$retired_path"
done

# Secrets directory setup
echo ""
echo "Setting up secrets directory..."

SECRETS_DIR="$HOME/.secrets"

if [[ ! -d "$SECRETS_DIR" ]]; then
    mkdir -p "$SECRETS_DIR"
    chmod 700 "$SECRETS_DIR"
    echo "  Created $SECRETS_DIR with restricted permissions (700)"
else
    echo "  $SECRETS_DIR already exists"
fi

# Personal weather location (kept out of the public dotfiles repository)
PERSONAL_WEATHER_LOCATION_FILE="$SECRETS_DIR/personal-weather-location"

if [[ ! -f "$PERSONAL_WEATHER_LOCATION_FILE" ]]; then
    echo "  Please create $PERSONAL_WEATHER_LOCATION_FILE with a ZIP code or city name"
else
    chmod 600 "$PERSONAL_WEATHER_LOCATION_FILE"
    echo "  $PERSONAL_WEATHER_LOCATION_FILE already exists"
fi

# OpenCode AGENTS.md (stow can't selectively ignore root vs nested AGENTS.md)
echo ""
echo "Setting up OpenCode AGENTS.md..."
if [[ "$GNARBOX_PROFILE" == true ]]; then
    # Unlink only paths this repository previously stowed. App-owned files,
    # sessions, and foreign links stay untouched for an explicit migration.
    OPENCODE_DIR="$HOME/.config/opencode"
    OPENCODE_REPO_DIR="$(resolve_path "$REPO_ROOT/dot-config/opencode")"
    if [[ -L "$OPENCODE_DIR" ]]; then
        if [[ "$(resolve_path "$OPENCODE_DIR")" == "$OPENCODE_REPO_DIR" ]]; then
            rm "$OPENCODE_DIR"
            echo "  Removed repository-owned OpenCode directory link"
        fi
    elif [[ -d "$OPENCODE_DIR" ]]; then
        for name in AGENTS.md agents opencode.json plugins; do
            link="$OPENCODE_DIR/$name"
            if [[ -L "$link" && "$(resolve_path "$link")" == "$OPENCODE_REPO_DIR/$name" ]]; then
                rm "$link"
                echo "  Removed repository-owned OpenCode link: $name"
            fi
        done
    fi
    echo "  Skipped (Gnarbox uses Pi instead of OpenCode)"
else
    OPENCODE_AGENTS_SRC="$REPO_ROOT/dot-config/opencode/AGENTS.md"
    OPENCODE_AGENTS_DEST="$HOME/.config/opencode/AGENTS.md"

    if [[ -e "$OPENCODE_AGENTS_DEST" ]] &&
        [[ "$(resolve_path "$OPENCODE_AGENTS_DEST")" == "$(resolve_path "$OPENCODE_AGENTS_SRC")" ]]; then
        echo "  $OPENCODE_AGENTS_DEST already resolves to the repository source"
    elif [[ -L "$OPENCODE_AGENTS_DEST" ]]; then
        echo "  WARNING: $OPENCODE_AGENTS_DEST is a foreign or broken symlink, skipping"
    elif [[ -f "$OPENCODE_AGENTS_DEST" ]]; then
        if cmp -s "$OPENCODE_AGENTS_SRC" "$OPENCODE_AGENTS_DEST"; then
            rm "$OPENCODE_AGENTS_DEST"
            ln -s "$OPENCODE_AGENTS_SRC" "$OPENCODE_AGENTS_DEST"
            echo "  Replaced identical regular file with link to $OPENCODE_AGENTS_SRC"
        else
            echo "  WARNING: $OPENCODE_AGENTS_DEST differs from the source, skipping"
        fi
    elif [[ -e "$OPENCODE_AGENTS_DEST" ]]; then
        echo "  WARNING: $OPENCODE_AGENTS_DEST is not a regular file, skipping"
    else
        ln -s "$OPENCODE_AGENTS_SRC" "$OPENCODE_AGENTS_DEST"
        echo "  Linked $OPENCODE_AGENTS_DEST -> $OPENCODE_AGENTS_SRC"
    fi
fi

# Antigravity global AGENTS.md (dot-gemini is excluded from stow so local runtime state stays out of Git)
echo ""
echo "Setting up Antigravity AGENTS.md..."
if [[ "$PLATFORM" == "macos" || -d "$HOME/.gemini" ]]; then
    GEMINI_AGENTS_SRC="$REPO_ROOT/dot-gemini/config/AGENTS.md"
    GEMINI_AGENTS_DIR="$HOME/.gemini/config"
    GEMINI_AGENTS_DEST="$GEMINI_AGENTS_DIR/AGENTS.md"

    mkdir -p "$GEMINI_AGENTS_DIR"
    if [[ -e "$GEMINI_AGENTS_DEST" ]] &&
        [[ "$(resolve_path "$GEMINI_AGENTS_DEST")" == "$(resolve_path "$GEMINI_AGENTS_SRC")" ]]; then
        echo "  $GEMINI_AGENTS_DEST already resolves to the repository source"
    elif [[ -L "$GEMINI_AGENTS_DEST" ]]; then
        echo "  WARNING: $GEMINI_AGENTS_DEST is a foreign or broken symlink, skipping"
    elif [[ -f "$GEMINI_AGENTS_DEST" ]]; then
        if cmp -s "$GEMINI_AGENTS_SRC" "$GEMINI_AGENTS_DEST"; then
            rm "$GEMINI_AGENTS_DEST"
            ln -s "$GEMINI_AGENTS_SRC" "$GEMINI_AGENTS_DEST"
            echo "  Replaced identical regular file with link to $GEMINI_AGENTS_SRC"
        else
            echo "  WARNING: $GEMINI_AGENTS_DEST differs from the source, skipping"
        fi
    elif [[ -e "$GEMINI_AGENTS_DEST" ]]; then
        echo "  WARNING: $GEMINI_AGENTS_DEST is not a regular file, skipping"
    else
        ln -s "$GEMINI_AGENTS_SRC" "$GEMINI_AGENTS_DEST"
        echo "  Linked $GEMINI_AGENTS_DEST -> $GEMINI_AGENTS_SRC"
    fi
else
    echo "  Skipped (no ~/.gemini directory on $PLATFORM)"
fi

# Agent skills — the skill pool in dot-agents/skills, curated per harness.
# Curation arrays and ownership logic live in scripts/reconcile-agent-skills.sh.
echo ""
echo "Setting up agent skills..."

if [[ "$GNARBOX_PROFILE" == true ]]; then
    RECONCILE_OPENCODE_SKILLS=0 "$REPO_ROOT/scripts/reconcile-agent-skills.sh" --apply
else
    "$REPO_ROOT/scripts/reconcile-agent-skills.sh" --apply
fi

# Rex agent sessions: resume Claude/Hermes/Pi in their panes after a Rex server restart.
echo ""
echo "Setting up Rex agent-session restore..."
"$REPO_ROOT/scripts/reconcile-rex-agent-sessions.sh" --apply || \
    echo "  (Rex agent-session restore incomplete; resolve the reported file and re-run)"

# Pi extensions owned by this repository (e.g. /subscription, the Claude subscription in use).
echo ""
echo "Setting up Pi extensions..."
"$REPO_ROOT/scripts/reconcile-pi-extensions.sh" --apply || \
    echo "  (Pi extensions incomplete; resolve the reported file and re-run)"

# Pi reaches Claude through Claude Code (plan limits), not a direct subscription
# login that Anthropic bills as extra usage.
echo ""
"$REPO_ROOT/scripts/reconcile-pi-claude-code.sh" --apply || \
    echo "  (Pi Claude Code provider incomplete; resolve the reported problem and re-run)"

# Pinned third-party Pi packages (web search, hashline edits) for any model.
echo ""
"$REPO_ROOT/scripts/reconcile-pi-packages.sh" --apply || \
    echo "  (Pi packages incomplete; resolve the reported problem and re-run)"

# pstack's own Pi agent directory (~/.pi/pstack) for unattended builds; kept
# apart from ~/.pi/agent so pstack's skills don't load into every Pi session.
echo ""
"$REPO_ROOT/scripts/reconcile-pi-pstack.sh" --apply || \
    echo "  (Pi pstack directory incomplete; resolve the reported problem and re-run)"

# Matt Pocock's skills, from one checkout at its source record's pin: listed in Pi's
# settings, linked into Claude Code and OpenCode (not OpenCode on Gnarbox).
echo ""
if [[ "$GNARBOX_PROFILE" == true ]]; then
    RECONCILE_OPENCODE_SKILLS=0 "$REPO_ROOT/scripts/reconcile-mattpocock-skills.sh" --apply || \
        echo "  (Matt Pocock's skills incomplete; resolve the reported problem and re-run)"
else
    "$REPO_ROOT/scripts/reconcile-mattpocock-skills.sh" --apply || \
        echo "  (Matt Pocock's skills incomplete; resolve the reported problem and re-run)"
fi

# Repository commands for agents (forgejo-map), linked into ~/.local/bin.
echo ""
"$REPO_ROOT/scripts/reconcile-agent-commands.sh" --apply || \
    echo "  (Agent commands incomplete; resolve the reported conflict and re-run)"

# Pi trusts the bots' parent directory, so a bot's .pi/settings.json applies in Pi.
echo ""
echo "Setting up Pi trust for the bot directories..."
if command -v node >/dev/null 2>&1; then
    node "$REPO_ROOT/scripts/reconcile-pi-bots-trust.mjs" --apply || \
        echo "  (Pi trust for the bots incomplete; resolve the reported problem and re-run)"
else
    echo "  Skipped (node is not installed)"
fi

# Retired third-party agent memory (Hindsight, context-mode, claude-mem):
# remove only their known entries from machine-local Claude/Pi/OpenCode JSON.
echo ""
echo "Removing retired agent-memory wiring..."
python3 "$REPO_ROOT/scripts/retire-agent-memory.py" --apply || \
    echo "  (retired agent-memory cleanup incomplete; resolve the reported file and re-run)"

# Git-backed Hermes-local assets are installed explicitly rather than stowing
# ~/.hermes, which also contains credentials, databases, logs, and live state.
echo ""
echo "Setting up Hermes managed assets..."

HERMES_INSTALLER="$REPO_ROOT/hermes/install.py"
if [[ "$PLATFORM" != "macos" ]]; then
    echo "  Skipped (the managed Hermes install is on Studio)"
elif [[ ! -f "$HERMES_INSTALLER" ]]; then
    echo "  ERROR: Hermes installer not found at $HERMES_INSTALLER"
elif [[ "$(scutil --get LocalHostName 2>/dev/null || hostname -s)" != "Bryans-Mac-Studio" ]]; then
    echo "  Skipped (Studio-only assets)"
else
    python3 "$HERMES_INSTALLER" --adopt-identical
fi

echo ""
echo "Platform-specific configuration complete!"
echo ""
echo "Note: Run this script after the platform-appropriate Stow selection in README.md"
echo ""
if [[ "$PLATFORM" == "macos" ]]; then
    echo "Additional manual step:"
    echo "  - GPG: ln -s ~/code/dotfiles/dot-gnupg/gpg-agent.conf ~/.gnupg/gpg-agent.conf"
else
    echo "GPG: use a machine-local Linux pinentry config if enabling commit signing; do not link pinentry-mac."
fi
