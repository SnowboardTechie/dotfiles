# Agent commands on PATH

`scripts/reconcile-agent-commands.sh` links each executable in `dot-agents/bin/` (`file-gripe`, `forgejo-map` and `gws`) into
`~/.local/bin`. It repairs its own stale links, and refuses, with exit 1 in both modes, to replace anything else.

## Sub-features

- `link`: in a home that already holds `~/.local/share/note`, check reports `MISSING … (would link)` and the home's
  tree is unchanged; apply changes nothing in the tree but `~/.local/bin/` and the three links; a second apply leaves the tree
  identical and reports `OK`.
- `runs-through-link`: the linked `forgejo-map` finds the Wayfinder adapter through the link (`--help`), and outside a
  Git repository without `--origin` it stops with exit 2 and says to pass `--origin`. The linked `gws` runs the next
  `gws` on `PATH` with the file credential backend. The linked `file-gripe` finds its script (`--help`), and stops with
  exit 2, calling neither `gh` nor `tea`, outside a repository and for a work repository's origin.
- `stale`: for each command, a dangling link whose target ends in `dot-agents/bin/<command>` (a removed worktree) is called `STALE` by
  check, the home's tree is unchanged by check, and apply repoints it here.
- `foreign`: for each command, a regular file, and a live link into another checkout, are reported as `CONFLICT` with exit 1 in check
  and apply, and the home is unchanged.

## How to get to it (user POV)

- `scripts/reconcile-agent-commands.sh --check|--apply`; the last reconciler of `setup-omarchy.sh` and a step of
  `setup-platform-configs.sh`. Then `forgejo-map …`, `gws …` or `file-gripe …` from any shell with `~/.local/bin` on `PATH`.

## Driving it with dotfiles-verify

Preconditions:

- `doctor` passes. Stubs: `gws` (the real CLI behind the wrapper), and `gh` and `tea`, which only record calls.

- `$V run agent-commands`. Each sub-feature is one step. The `foreign` step runs once with a file and once with a live
  link, compares trees before and after both modes, and checks each exit code.

## Gotchas

- `forgejo-map frontier` is driven only to its no-origin refusal; nothing reaches Forgejo (the sandbox has no network).
  The adapter's own behaviour is tested in `dot-agents/forgejo-tracker/tests/test_forgejo_wayfinder.py`.
- `file-gripe` is driven only to its refusals. Filing, labels and the public-repository scrub are tested against a fake
  forge in `tests/test-file-gripe.py`.
- The journey names the commands it covers and fails when `dot-agents/bin/` holds another one: add it to `COMMANDS`,
  with a step that runs it through its link.
- The `PATH` note (`~/.local/bin is not on PATH`) always prints here; nothing asserts on it.
