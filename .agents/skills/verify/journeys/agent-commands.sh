# agent-commands.sh
# forgejo-map, gws and file-gripe in ~/.local/bin: linked, each runs through its link, stale links of a removed worktree are repaired, foreign files or live links elsewhere are reported with exit 1 and kept.
R="$REPO/scripts/reconcile-agent-commands.sh"
BIN="$REPO/dot-agents/bin"
COMMANDS=(file-gripe forgejo-map gws)   # every executable in dot-agents/bin, in tree order
expect "this journey covers every command in dot-agents/bin" test "$(cd "$BIN" && echo *)" = "${COMMANDS[*]}"

step "fresh home: check, then apply"
H="$(new_home fresh)"
mkdir -p "$H/.local/share"; echo "app data" >"$H/.local/share/note"   # something already in the home
capture "$H" before; BEFORE="$TREE"
drive check "$H" -- "$R" --check
capture "$H" after-check
expect "check left the home unchanged" same_file "$BEFORE" "$TREE"
expect "check exits 0" test "$RC" -eq 0
for name in "${COMMANDS[@]}"; do
    expect "check says it would link $name" has "$OUT" "MISSING $H/.local/bin/$name (would link)"
done
drive apply "$H" -- "$R" --apply
expect "apply exits 0" test "$RC" -eq 0
LINKS=".local/bin/"
for name in "${COMMANDS[@]}"; do
    expect "$name links to this checkout" links_to "$H/.local/bin/$name" "$BIN/$name"
    LINKS+=$'\n'".local/bin/$name -> $BIN/$name"
done
capture "$H" after-apply; APPLIED="$TREE"
expect "apply changed nothing but the links" \
    bash -c 'diff <(grep -v "^\.local/bin" "$1") <(grep -v "^\.local/bin" "$2") >/dev/null && [[ "$(grep "^\.local/bin" "$2")" == "$3" ]]' \
    _ "$BEFORE" "$APPLIED" "$LINKS"
drive apply-again "$H" -- "$R" --apply
capture "$H" after-second-apply
expect "second apply left the home identical" same_file "$APPLIED" "$TREE"
expect "second apply exits 0" test "$RC" -eq 0
for name in "${COMMANDS[@]}"; do
    expect "second apply reports $name OK" has "$OUT" "OK   $H/.local/bin/$name"
done

step "forgejo-map runs through its link"
drive help "$H" -- "$H/.local/bin/forgejo-map" --help
expect "--help exits 0" test "$RC" -eq 0
expect "--help is the Wayfinder adapter's" has "$OUT" "Deterministic Forgejo adapter for Wayfinder maps"
mkdir -p "$H/not-a-repo"
drive no-origin "$H/not-a-repo" -- "$H/.local/bin/forgejo-map" frontier
expect "outside a repository, no --origin stops with exit 2" test "$RC" -eq 2
expect "and says to pass --origin" has "$OUT" "pass --origin"

step "gws runs through its link"
stub gws 'echo "real gws, backend $GOOGLE_WORKSPACE_CLI_KEYRING_BACKEND, args $*"'
drive gws "$H" -- "$H/.local/bin/gws" calendar list
expect "gws runs the real gws with the file credential backend" has "$OUT" "real gws, backend file, args calendar list"

step "file-gripe runs through its link and refuses what isn't a personal repository"
stub gh 'echo "$*" >>"__CALLS__"'
stub tea 'echo "$*" >>"__CALLS__"'
GRIPE=(--title t --happened h --repro r --cost c)
drive gripe-help "$H" -- "$H/.local/bin/file-gripe" --help
expect "file-gripe --help exits 0" test "$RC" -eq 0
expect "file-gripe --help is file_gripe.py's" has "$OUT" "usage: file-gripe"
drive gripe-no-origin "$H/not-a-repo" -- "$H/.local/bin/file-gripe" "${GRIPE[@]}"
expect "file-gripe outside a repository exits 2" test "$RC" -eq 2
expect "file-gripe outside a repository says to pass --origin" has "$OUT" "--origin"
drive gripe-disallowed "$H" -- "$H/.local/bin/file-gripe" --origin https://github.com/HHS/simpler-grants-gov.git "${GRIPE[@]}"
expect "file-gripe for a work repository exits 2" test "$RC" -eq 2
expect "file-gripe for a work repository says it is not a personal one" has "$OUT" "not a personal repository"
expect "file-gripe asked neither forge" test -z "$(calls "$H" gh)$(calls "$H" tea)$(calls "$H/not-a-repo" gh)$(calls "$H/not-a-repo" tea)"

step "stale links left by a removed worktree are repaired"
H="$(new_home stale)"
mkdir -p "$H/.local/bin"
for name in "${COMMANDS[@]}"; do
    ln -s "/gone/dotfiles.old-worktree/dot-agents/bin/$name" "$H/.local/bin/$name"
done
capture "$H" stale-before; BEFORE="$TREE"
drive check-stale "$H" -- "$R" --check
expect "check exits 0 on stale links" test "$RC" -eq 0
for name in "${COMMANDS[@]}"; do
    expect "check calls $name stale" has "$OUT" "STALE $H/.local/bin/$name"
done
capture "$H" stale-after-check
expect "check left the stale home unchanged" same_file "$BEFORE" "$TREE"
drive apply-stale "$H" -- "$R" --apply
expect "apply exits 0 on stale links" test "$RC" -eq 0
for name in "${COMMANDS[@]}"; do
    expect "the $name link now points here" links_to "$H/.local/bin/$name" "$BIN/$name"
done

step "foreign entries are kept and fail the run"
for kind in file live-link; do
    H="$(new_home "foreign-$kind")"
    mkdir -p "$H/.local/bin" "$H/other-checkout/dot-agents/bin"
    for name in "${COMMANDS[@]}"; do
        if [[ $kind == file ]]; then
            printf '#!/bin/sh\necho mine\n' >"$H/.local/bin/$name"
        else
            printf '#!/bin/sh\necho other\n' >"$H/other-checkout/dot-agents/bin/$name"
            ln -s "$H/other-checkout/dot-agents/bin/$name" "$H/.local/bin/$name"
        fi
    done
    capture "$H" "foreign-$kind-before"; BEFORE="$TREE"
    for mode in check apply; do
        drive "foreign-$kind-$mode" "$H" -- "$R" "--$mode"
        expect "$kind, $mode: exits 1" test "$RC" -eq 1
        for name in "${COMMANDS[@]}"; do
            expect "$kind, $mode: reports the $name conflict" has "$OUT" "CONFLICT: $H/.local/bin/$name"
        done
    done
    capture "$H" "foreign-$kind-after"
    expect "$kind: left exactly as it was" same_file "$BEFORE" "$TREE"
done
