#!/usr/bin/env bash
# reconcile-agent-skills.sh — link the curated skills from the personal skill pool
# (dot-agents/skills/) into each harness's skills directory.
#
# The *_SKILLS arrays below are the single canonical curation source.
# dot-agents/README.md documents the rationale; it does not duplicate the lists.
#
# Ownership rules (extracted unchanged from setup-platform-configs.sh):
#   - create or refresh links for curated skills in the skill pool
#   - prune only symlinks that resolve into the skill pool and are no longer curated
#   - preserve real directories, regular files, foreign and broken symlinks
#
# Requires only Bash plus the utilities the setup entry point already used
# (perl for path resolution). No Stow, no network, no elevation.

set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO_ROOT="$(cd "$SCRIPT_DIR/.." && pwd)"

usage() {
    cat <<'EOF'
Usage: reconcile-agent-skills.sh (--check | --apply)

  --check   Report the per-harness operations that --apply would perform.
            Never mutates the filesystem.
  --apply   Create/refresh curated skill links and prune stale skill pool
            links. Never touches real files, real directories, or symlinks
            that do not resolve into this repository's skill pool.

  RECONCILE_OPENCODE_SKILLS=0 retires only OpenCode links into the skill pool
            on machines that no longer run OpenCode; other harnesses are unchanged.
EOF
}

MODE=""
if [[ $# -eq 1 ]]; then
    case "$1" in
        --check) MODE="check" ;;
        --apply) MODE="apply" ;;
        -h|--help) usage; exit 0 ;;
    esac
fi
if [[ -z "$MODE" ]]; then
    if [[ $# -gt 0 ]]; then
        echo "ERROR: expected exactly one of --check or --apply, got: $*" >&2
    fi
    usage >&2
    exit 2
fi

resolve_path() {
    perl -MCwd -le 'print Cwd::abs_path($ARGV[0])' "$1"
}

# Skills retired from the skill pool. Their source directories no longer exist, so links to
# them are dangling — and `Cwd::abs_path` returns EMPTY for a dangling link whose
# *parent* component is also missing, which would classify them as "foreign" and
# preserve them forever. Match the raw `readlink` target instead: it needs no
# filesystem to resolve, so the outcome is the same on every platform.
#
# This is an exact allowlist of historical targets, never a pattern. Every
# other broken or foreign link is still preserved untouched. `vault-capture`
# was replaced by the backend-neutral `knowledge-capture` router (2026-09-16);
# `apple-notes-pkm` was removed when the personal vault returned to Markdown
# (2026-10-31). The local `code-review` split into `pr-self-review`'s review
# contract and `teammate-pr-review` (2026-11-16). The six skills adapted from
# Matt Pocock's retired the same day in favour of his own (`grilling`,
# `wayfinder`, `tdd`, `diagnosing-bugs`, `codebase-architecture` for his
# `codebase-design` and `improve-codebase-architecture`, `guided-learning` for
# his `teach`). `multiagent-pr-review` (opt-in Claude Opus + GPT review) retired
# on 2026-12-11 in favour of the always-on two-session Opus + Neon review built
# into `pr-self-review`, `teammate-pr-review` and `pre-review-cleanup`. His
# skills never come from the skill pool:
# scripts/reconcile-mattpocock-skills.sh links them into Claude Code and
# OpenCode and lists them in Pi's settings.
RETIRED_SKILL_POOL_TARGETS=(agent-workspace git-master vault-capture apple-notes-pkm code-review
    grilling wayfinder tdd diagnosing-bugs codebase-architecture guided-learning
    bot-planning bot-reminders rex gamedev obsidian find-skills superwhisper-meetings weekly-planning
    hex-meeting-notes multiagent-pr-review
    # Retired 2026-12-16: dual_review_runner.py drives both cold reviewers (Opus and Neon) natively
    # from dot-agents/agent-config.json, so Antigravity's bridge skill is no longer needed.
    dual-pr-review
    # Retired 2026-12-22: no session, bot or scheduled job had opened them in a month.
    catalog-review dependency-triage dx-preview proven-cores sync-hold-branch technical-demo-preparation)

is_retired_skill_pool_link() { # <link-path> -> 0 when it names a skill retired from the skill pool
    local raw legacy
    raw="$(readlink "$1" 2>/dev/null || true)"
    [[ -n "$raw" ]] || return 1
    for legacy in "${RETIRED_SKILL_POOL_TARGETS[@]}"; do
        if [[ "$raw" == "$SKILLS_SRC/$legacy" || "$raw" == "$HOME/code/dotfiles/dot-agents/skills/$legacy" ]]; then
            return 0
        fi
    done
    return 1
}

SKILLS_SRC="$(resolve_path "$REPO_ROOT/dot-agents/skills")"

# Matt Pocock's checkout, whose per-skill links in the Claude Code and OpenCode
# directories scripts/reconcile-mattpocock-skills.sh owns. They are left alone
# like any foreign link, but counted rather than listed one by one.
MATTPOCOCK_CHECKOUT="$HOME/.local/share/mattpocock-skills"

if [[ -z "$SKILLS_SRC" || ! -d "$SKILLS_SRC" ]]; then
    echo "ERROR: skill pool not found at $REPO_ROOT/dot-agents/skills" >&2
    exit 1
fi

# Common core shared by Shared (~/.agents/skills), Claude, OpenCode, and Pi: dev/PR and PKM.
# PKM: vault-pkm (every Markdown vault, including the personal ~/second-brain)
# and knowledge-capture (the router that decides between the personal vault and a workspace's vault).
# black-box-verification is a shared verification method, so every harness receives it.
COMMON_SKILLS=(ship worktrunk update-pr-description pr-self-review teammate-pr-review
    vault-pkm knowledge-capture session-handoff skill-retrospective
    black-box-verification watch-video)

# Matt Pocock's curated skills are not in these lists: one checkout of his
# repository serves Shared (~/.agents/skills), Claude Code, and OpenCode through
# scripts/reconcile-mattpocock-skills.sh.
# No skill in the skill pool may share a name with one of his. Reviewing other people's PRs
# is `teammate-pr-review` (in COMMON_SKILLS), which loads his `code-review`.

# Shared (~/.agents/skills) serves Pi, the Antigravity CLI and Claude Code alike
# (34 portable dev, SGG, VPS, life-ops and Rex orchestration skills). The Rex
# workflows (next-session, draw-it, coding-agent-handoff-supervision) are here,
# not Pi-only, because the Antigravity CLI drives Rex background agents too.
SHARED_SKILLS=("${COMMON_SKILLS[@]}"
    manual-merge issue-create issue-plan issue-work loop-issue
    adr-and-spec-coach dx-target conforming-tech-specs
    dependency-review sprint-deliverable-update
    pre-review-cleanup pr-feedback-response voice-bryan
    server-update-checks yunohost-updates
    meeting-notes personal-calendar mt-bachelor-conditions manta-notes manta-review
    next-session draw-it coding-agent-handoff-supervision)

PI_SKILLS=("${SHARED_SKILLS[@]}")

CLAUDE_SKILLS=("${SHARED_SKILLS[@]}")

OPENCODE_SKILLS=("${COMMON_SKILLS[@]}"
    manual-merge issue-create issue-plan issue-work loop-issue
    adr-and-spec-coach conforming-tech-specs
    voice-bryan)

# Antigravity-only add-ons (~/.gemini/config/skills), layered beside Shared (~/.agents/skills).
# Empty since dual-pr-review retired (2026-12-16); still reconciled so its old links are pruned.
ANTIGRAVITY_SKILLS=()

# Print an operation line. Operations mutate only under --apply; check mode
# reports the identical plan with a "would" prefix.
op() {
    local verb="$1" detail="$2"
    if [[ "$MODE" == "check" ]]; then
        echo "  would $verb: $detail"
    else
        echo "  $verb: $detail"
    fi
}

# Reconcile one harness's skills directory against its curated list.
# Check and apply share every decision; apply additionally executes the
# owned operations (rm/mkdir/ln) that check only reports.
reconcile_tool() {
    local label="$1" dest="$2" legacy_dest="$3"; shift 3
    local wanted=("$@")
    local existing name tgt w keep fresh=0
    local n_create=0 n_refresh=0 n_ok=0 n_prune=0 n_foreign=0 n_collide=0 n_untouched=0 n_missing=0 n_his=0

    echo ""
    echo "$label ($dest):"

    # Replace known whole-directory layouts from before the per-skill links into the skill pool.
    # A foreign destination symlink may be independently managed.
    if [[ -L "$dest" ]]; then
        tgt="$(resolve_path "$dest")"
        if [[ "$tgt" == "$SKILLS_SRC" || ( -n "$legacy_dest" && "$tgt" == "$legacy_dest" ) ]]; then
            op "replace legacy whole-directory link with a directory" "$dest"
            if [[ "$MODE" == "apply" ]]; then
                rm "$dest"
            fi
            fresh=1
        else
            echo "  WARNING: destination is a foreign symlink; skipping $label"
            return 0
        fi
    elif [[ -e "$dest" && ! -d "$dest" ]]; then
        echo "  WARNING: destination exists and is not a directory; skipping $label"
        return 0
    elif [[ ! -e "$dest" ]]; then
        fresh=1
    fi

    if [[ "$MODE" == "apply" ]]; then
        mkdir -p "$dest"
    fi

    # Scan pass: prune stale skill pool links, report foreign links that are
    # preserved, count foreign real entries. Skipped when the destination
    # does not exist yet (or is a legacy link that check mode leaves in place).
    if [[ $fresh -eq 0 || "$MODE" == "apply" ]]; then
        for existing in "$dest"/*; do
            if [[ ! -e "$existing" && ! -L "$existing" ]]; then
                continue
            fi
            name="$(basename "$existing")"
            keep=0
            for w in "${wanted[@]+"${wanted[@]}"}"; do
                if [[ "$w" == "$name" ]]; then keep=1; break; fi
            done
            if [[ -L "$existing" ]]; then
                tgt="$(resolve_path "$existing")"
                case "$tgt" in
                    "$SKILLS_SRC"/*)
                        if [[ $keep -eq 0 ]]; then
                            op "prune stale skill pool link" "$name"
                            if [[ "$MODE" == "apply" ]]; then
                                rm "$existing"
                            fi
                            n_prune=$((n_prune + 1))
                        fi
                        ;;
                    *)
                        if [[ $keep -eq 0 ]] && is_retired_skill_pool_link "$existing"; then
                            # A dangling link to a skill retired from the skill pool. Resolution
                            # cannot see through it, so the raw target decides.
                            op "prune retired skill pool link" "$name"
                            if [[ "$MODE" == "apply" ]]; then
                                rm "$existing"
                            fi
                            n_prune=$((n_prune + 1))
                        elif [[ $keep -eq 0 && "$(readlink "$existing")" == "$MATTPOCOCK_CHECKOUT/skills/"* ]]; then
                            n_his=$((n_his + 1))
                        elif [[ $keep -eq 0 ]]; then
                            # Foreign or broken symlink (e.g. Omarchy package skills):
                            # never touched. Curated-name collisions are reported in
                            # the link pass instead.
                            echo "  preserved (foreign symlink): $name"
                            n_foreign=$((n_foreign + 1))
                        fi
                        ;;
                esac
            else
                # Real directory or file: never touched. Curated-name
                # collisions are reported in the link pass instead.
                if [[ $keep -eq 0 ]]; then
                    n_untouched=$((n_untouched + 1))
                fi
            fi
        done
    fi

    # Link pass: create or refresh curated links owned by the skill pool.
    for name in "${wanted[@]+"${wanted[@]}"}"; do
        if [[ ! -d "$SKILLS_SRC/$name" ]]; then
            echo "  WARNING: skill '$name' not in the skill pool, skipping"
            n_missing=$((n_missing + 1))
            continue
        fi
        if [[ $fresh -eq 1 && "$MODE" == "check" ]]; then
            op "create link" "$name"
            n_create=$((n_create + 1))
            continue
        fi
        if [[ -L "$dest/$name" ]]; then
            raw="$(readlink "$dest/$name" 2>/dev/null || true)"
            tgt="$(resolve_path "$dest/$name")"
            if [[ "$raw" == "$SKILLS_SRC/$name" ]]; then
                n_ok=$((n_ok + 1))
            elif [[ "$tgt" == "$SKILLS_SRC/$name" ]]; then
                op "refresh skill pool link" "$name"
                if [[ "$MODE" == "apply" ]]; then
                    ln -sfn "$SKILLS_SRC/$name" "$dest/$name"
                fi
                n_refresh=$((n_refresh + 1))
            else
                case "$tgt" in
                    "$SKILLS_SRC"/*)
                        op "refresh skill pool link" "$name"
                        if [[ "$MODE" == "apply" ]]; then
                            ln -sfn "$SKILLS_SRC/$name" "$dest/$name"
                        fi
                        n_refresh=$((n_refresh + 1))
                        ;;
                    *)
                        echo "  WARNING: $label/$name is a foreign symlink; preserved, not linked"
                        n_collide=$((n_collide + 1))
                        ;;
                esac
            fi
        elif [[ -e "$dest/$name" ]]; then
            echo "  WARNING: $label/$name exists and is not a symlink; preserved, not linked"
            n_collide=$((n_collide + 1))
        else
            op "create link" "$name"
            if [[ "$MODE" == "apply" ]]; then
                ln -sfn "$SKILLS_SRC/$name" "$dest/$name"
            fi
            n_create=$((n_create + 1))
        fi
    done

    echo "  summary: $n_create create, $n_refresh refresh, $n_ok ok, $n_prune prune," \
        "$n_foreign foreign preserved, $n_collide collisions preserved," \
        "$n_untouched foreign real entries untouched, $n_missing missing"
    if [[ $n_his -gt 0 ]]; then
        echo "  $n_his links to Matt Pocock's skills left to scripts/reconcile-mattpocock-skills.sh"
    fi
    return 0
}

echo "Reconciling agent skills ($MODE) from $SKILLS_SRC"

reconcile_tool "Claude"   "$HOME/.claude/skills"          "$REPO_ROOT/dot-claude/skills"          "${CLAUDE_SKILLS[@]}"
if [[ "${RECONCILE_OPENCODE_SKILLS:-1}" == "0" ]]; then
    reconcile_tool "OpenCode" "$HOME/.config/opencode/skills" "$REPO_ROOT/dot-config/opencode/skills"
else
    reconcile_tool "OpenCode" "$HOME/.config/opencode/skills" "$REPO_ROOT/dot-config/opencode/skills" "${OPENCODE_SKILLS[@]}"
fi
reconcile_tool "Shared"      "$HOME/.agents/skills"          ""                                      "${SHARED_SKILLS[@]}"
reconcile_tool "Pi"          "$HOME/.pi/agent/skills"        ""                                      "${PI_SKILLS[@]}"
reconcile_tool "Antigravity" "$HOME/.gemini/config/skills"   ""                                      "${ANTIGRAVITY_SKILLS[@]+"${ANTIGRAVITY_SKILLS[@]}"}"

echo ""
if [[ "$MODE" == "check" ]]; then
    echo "Check complete — no changes were made."
else
    echo "Apply complete."
fi
