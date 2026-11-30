# Portable shell aliases — shared by zsh (macOS/NixOS) and bash (Omarchy).
#
# Contract: bash- and zsh-compatible only (plain aliases, [[ ]], simple
# functions). No prompt, completion, or platform-owned behavior. Anything
# tool-dependent is guarded with `command -v` so sourcing is safe on machines
# where the tool is absent.
#
# Loaded by:
#   - dot-config/zsh/aliases.zsh (full-ownership macOS/NixOS installs)
#   - a marked source line in ~/.bashrc on Omarchy, managed by
#     scripts/reconcile-shell-additions.sh
#
# The eza ls-family (ls/ll/la/lt...) is intentionally NOT here: Omarchy ships
# its own eza aliases, and those win on Omarchy machines. The zsh config defines
# the personal flavors for machines this repo fully owns.

# Modern tool replacements
if command -v bat >/dev/null 2>&1; then
  alias cat="bat"
fi
if command -v nvim >/dev/null 2>&1; then
  alias vim="nvim"
  alias vi="nvim"
fi

# Utility aliases
alias clr="clear"
if command -v podman >/dev/null 2>&1; then
  alias docker="podman"
fi
if command -v fzf >/dev/null 2>&1; then
  alias fman="compgen -c | fzf | xargs man"
fi
# Studio-only Claude agent view for Hermes-managed background sessions.
if command -v scutil >/dev/null 2>&1; then
  _local_hostname="$(scutil --get LocalHostName 2>/dev/null)"
else
  _local_hostname="$(hostname -s 2>/dev/null)"
fi
if [[ "$_local_hostname" == "Bryans-Mac-Studio" ]] && command -v claude >/dev/null 2>&1; then
  alias hermes-claude='CLAUDE_CONFIG_DIR="$HOME/.hermes/claude-code-worker" claude agents'
  # Claude Code on Bryan's personal Max subscription, from any directory.
  alias claude-personal='CLAUDE_CONFIG_DIR="$HOME/.claude-personal" claude'
  # Same split as hermes below: under ~/code/sgg plain `claude` uses the default login
  # (the Agile Six work subscription); everywhere else it uses the personal subscription. An
  # explicit CLAUDE_CONFIG_DIR always wins; `command claude` reaches the work subscription anywhere.
  claude() {
    if [[ -z "$CLAUDE_CONFIG_DIR" ]]; then
      case "$PWD/" in
        "$HOME/code/sgg/"*) ;;
        *) CLAUDE_CONFIG_DIR="$HOME/.claude-personal" command claude "$@"; return ;;
      esac
    fi
    command claude "$@"
  }
fi
if [[ "$_local_hostname" == "Bryans-Mac-Studio" ]] && command -v hermes >/dev/null 2>&1; then
  # Work sessions under ~/code/sgg open the sgg profile (work subscription); everywhere
  # else Hermes keeps its default profile (personal). Only chat-style starts are routed:
  # no subcommand, a leading flag or `chat`, and no explicit profile or HERMES_HOME.
  hermes() {
    local _arg _route=1
    case "$PWD/" in
      "$HOME/code/sgg/"*) ;;
      *) _route=0 ;;
    esac
    [[ -n "$HERMES_HOME" ]] && _route=0
    case "${1:-}" in
      ""|-*|chat) ;;
      *) _route=0 ;;
    esac
    for _arg in "$@"; do
      case "$_arg" in
        -p|--profile|--profile=*) _route=0 ;;
      esac
    done
    if [[ $_route -eq 1 ]]; then
      command hermes -p sgg "$@"
    else
      command hermes "$@"
    fi
  }
fi
unset _local_hostname
# Pi follows the claude rule above: under ~/code/sgg plain `pi` uses the default Claude
# login (the work subscription); everywhere else the personal plan. pi-claude-code passes
# PI_CLAUDE_CODE_CONFIG_DIR on as CLAUDE_CONFIG_DIR; the work subscription means leaving it
# unset. An explicit PI_CLAUDE_CODE_CONFIG_DIR or CLAUDE_CONFIG_DIR wins, and
# `command pi` reaches the work subscription anywhere. `/subscription` inside Pi shows the
# subscription in use.
# Only defined where the personal login exists.
if [[ -d "$HOME/.claude-personal" ]] && command -v pi >/dev/null 2>&1; then
  pi() {
    if [[ -z "$PI_CLAUDE_CODE_CONFIG_DIR" && -z "$CLAUDE_CONFIG_DIR" ]]; then
      case "$PWD/" in
        "$HOME/code/sgg/"*) ;;
        *) PI_CLAUDE_CODE_CONFIG_DIR="$HOME/.claude-personal" command pi "$@"; return ;;
      esac
    fi
    command pi "$@"
  }
fi

# `pi-update` updates Pi and its installed packages (`pi update --all`, which is
# `pi update` and `pi update --extensions` in one), then restarts every running
# pi-bots bot so it loads the new install. A Pi left running across an update still
# asks for the old bundle's chunk files, which the update deletes, so its next model
# call fails with "Cannot find module ...openai-completions-<hash>.js" (steve-bot,
# 2026-11-30). `pi-bots bot restart` waits until the bot is idle. Arguments replace
# --all (`pi-update --extensions`). Pis open in Rex panes are left alone; it reminds
# you to restart them. Defined only where `pi` exists.
if command -v pi >/dev/null 2>&1; then
  pi-update() {
    local _before _after _bot _failed=0
    _before="$(command pi --version 2>/dev/null)"
    [[ $# -eq 0 ]] && set -- --all
    command pi update "$@" || return 1
    _after="$(command pi --version 2>/dev/null)"
    echo "pi ${_before:-?} -> ${_after:-?}"
    if ! command -v pi-bots >/dev/null 2>&1; then
      echo "pi-bots not found: no bots to restart"
    else
      while IFS= read -r _bot; do
        [[ -n "$_bot" ]] || continue
        printf 'restarting %s: ' "$_bot"
        pi-bots bot restart "$_bot" || _failed=1
      done < <(pi-bots bot status 2>/dev/null | python3 -c '
import json, sys
try:
    bots = json.load(sys.stdin)
except ValueError:
    bots = {}
for name, bot in sorted(bots.items()):
    if isinstance(bot, dict) and bot.get("running"):
        print(name)
')
    fi
    echo "Pis open in Rex panes still run the old install: quit and resume them (pi -c)."
    return "$_failed"
  }
fi

# `bot <name>` shows that bot's tab in the `bots` Rex session; `bot` lists the bots.
# The names come from the bot directories ($PI_BOTS_DIR, default ~/code/pi-bots/bots,
# each with an AGENTS.md and a pi-bots name: lower-case letters and digits), read on
# every call and every completion, so a bot made or retired with pi-bots is picked up
# without a new shell. bot-tab.py beside this file does the work. Only defined where
# the bot directories exist.
if [[ -d "${PI_BOTS_DIR:-$HOME/code/pi-bots/bots}" ]] && command -v python3 >/dev/null 2>&1; then
  if [[ -n "${BASH_VERSION:-}" ]]; then
    _BOT_TAB_PY="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)/bot-tab.py"
  else
    eval '_BOT_TAB_PY="${${(%):-%x}:A:h}/bot-tab.py"'
  fi
  if [[ -f "$_BOT_TAB_PY" ]]; then
    bot() { python3 "$_BOT_TAB_PY" "$@"; }
    _bot_names() {
      local _dir _name
      [[ -n "${ZSH_VERSION:-}" ]] && setopt local_options null_glob
      for _dir in "${PI_BOTS_DIR:-$HOME/code/pi-bots/bots}"/*/; do
        [[ -d "$_dir" ]] || continue
        _name="${_dir%/}"; _name="${_name##*/}"
        case "$_name" in *[!a-z0-9]*|"") continue ;; esac
        [[ -f "${_dir}AGENTS.md" ]] && printf '%s\n' "$_name"
      done
    }
    if [[ -n "${BASH_VERSION:-}" ]]; then
      _bot_complete() {
        COMPREPLY=($(compgen -W "$(_bot_names)" -- "${COMP_WORDS[COMP_CWORD]}"))
      }
      complete -F _bot_complete bot
    elif whence compdef >/dev/null 2>&1; then
      _bot() { (( CURRENT == 2 )) && compadd -- $(_bot_names); }
      compdef _bot bot
    fi
  else
    unset _BOT_TAB_PY
  fi
fi

# Git aliases
alias ga="git add"
alias gb="git branch"
alias gd="git diff"
alias gs="git status"
alias gst="git status"
alias gp="git push"
alias gl="git log --oneline --graph"
alias gco="git checkout"
alias gcob="git checkout -b"
alias gaa="git add --all"
alias gcm="git commit -m"
alias gbd="git branch -d"
alias gbD="git branch -D"
alias gpl="git pull"
alias gpF="git push --force"

# Git rebase helper
# Defaults to 3 commits back, otherwise use argument passed as:
# - Count if integer: interactive rebase last N commits
# - Commit hash or branch name if string: rebase onto that ref
# Example usage:
#   grb           # interactive rebase last 3 commits
#   grb 6         # interactive rebase last 6 commits
#   grb feature   # rebase onto branch 'feature'
#   grb abc1234   # rebase onto commit abc1234
grb() {
  local commits=${1:-3}
  if [[ $commits =~ ^[0-9]+$ ]]; then
    git rebase -i HEAD~$commits
  else
    git rebase $commits
  fi
}

# Navigation aliases (guarded: only for directories present on this machine)
if [[ -d "$HOME/code/dotfiles" ]]; then
  alias dotfiles="cd ~/code/dotfiles"
fi
if [[ -d "$HOME/code/nix-configs" ]]; then
  alias nix-configs="cd ~/code/nix-configs"
fi
if [[ -d "$HOME/code/sgg/HHS/simpler-grants-protocol" ]]; then
  alias sgp="cd ~/code/sgg/HHS/simpler-grants-protocol"
fi
if [[ -d "$HOME/second-brain" ]]; then
  # Opens Pi in the vault, the only thing done there. The subshell keeps the
  # caller's directory, and the pi() wrapper above picks the personal subscription.
  # `|| true`: with no such alias, unalias fails, and that would end a shell sourcing this under `set -e`.
  unalias second-brain 2>/dev/null || true
  second-brain() { (cd ~/second-brain && pi "$@"); }
fi

# Worktrunk aliases (git worktree management)
if command -v wt >/dev/null 2>&1; then
  alias wls="wt list"
  alias wsw="wt switch"
  alias wrm="wt remove"
  alias wmg="wt merge"
fi
