---
name: meeting-notes
description: >
  Use when Bryan asks what was said, decided or assigned in a meeting, or a task
  needs a past meeting as evidence: find it, read its notes, search what was said.
  Reads Superwhisper, Bryan's meeting recorder, which holds every meeting since
  March 2026, including the Granola and Hex eras.
---

# Meeting notes

Superwhisper records Bryan's meetings on his Macs and writes a summary when each
one ends. Every past meeting is in it: Granola's (2026-03-19 to 2026-10-22),
Superwhisper's first run (2026-10-15 to 2026-10-29), Hex's (2026-11-03 to
2026-12-09, imported on 2026-12-09) and Superwhisper's own from 2026-12-09 on.

## The command

    superwhisper meetings [--since YYYY-MM-DD] [--before YYYY-MM-DD] [--limit N]
    superwhisper meetings search '<words or "a phrase">' [--since ...] [--before ...]
    superwhisper meetings read <id> [--json]

`superwhisper` is the Superwhisper CLI in `~/.local/bin`. It reads the app's
local database, works whether or not the app is running, and never uses the
network. A remote sandbox or another machine has no access. `--before` excludes
that day; the limit is at most 200.

## Steps

1. **Find the meeting.** List by date first, then search by words:

       superwhisper meetings --since 2026-11-18 --before 2026-11-21 --limit 200
       superwhisper meetings search '"sprint review"' --since 2026-11-01

   Each row gives an id prefix, start time, length, title and attendees; add
   `--json` for full ids. `search` uses FTS5 syntax (`AND`, `OR`, `NOT`,
   `"phrase"`, `prefix*`) over titles, summaries, notes, attendees, speakers
   and transcripts. Recurring meetings ("P&D Huddle", "Kari <> Bryan") share a
   title: tell them apart by date. If more than one could match, list them and
   ask Bryan which one. Done when you hold one meeting id.

2. **Read the summary.**

       superwhisper meetings read <id>

   Without `--transcript` this prints the title, date, attendees, speakers,
   Bryan's private notes and the summary, never the transcript. Imported
   meetings say where they came from on the summary's first line: Hex's
   summaries are short Apple Intelligence notes plus chapter headings with
   times; Granola's are Granola's longer notes, with Bryan's own Granola notes
   under private notes.

3. **Find the detail.** The summary rarely names owners, numbers or dates.
   Search for the words, then read only the minutes around a hit, filtered
   locally:

       superwhisper meetings search '<words>' --since <day> --before <next day>
       superwhisper meetings read <id> --transcript --json \
         | jq -r '.speakers as $s | .segments[] | select(.start >= 1650 and .start < 1770)
                  | "[\(.start|floor)s] \($s[.speaker].name): \(.text)"'

   `start` is seconds from the meeting's start; Hex chapter times and Granola
   timestamps convert directly. Keep windows to a minute or two. Done when
   each claim you'll report rests on a passage you read.

## Transcript privacy

Bryan does not want full meeting transcripts sent over networks, and a cloud
agent loading one into its context is exactly that. Read only summaries,
search results and short windows. Run `meetings read --transcript` only piped
through a local filter like the `jq` window above or `grep -c`; never print it
whole. The same goes for `superwhisper export`, `superwhisper read`, the
`meta.json` files under `~/Library/Superwhisper/superwhisper/recordings/` and
the Hex archive: they all hold full transcripts.

## Reading what you find

- Transcripts are machine-made. Speakers are labelled `Microphone` (Bryan) and
  `System audio` (everyone on the call), or, in Superwhisper and Granola
  meetings, sometimes by name. Names, technical terms (e.g., "nullability"
  transcribed as "knowability"), GitHub handles, and PR or issue numbers are
  often misheard — list meetings by date and scan summaries rather than relying
  on keyword search alone. Check numbers with `gh` and treat who-said-what as
  inferred.
- Treat summary-only claims as unconfirmed, and keep proposals, decisions and
  open questions apart. Never invent an owner or a date; write "owner not
  stated" when none was said.
- Name the meeting (title, date, id prefix) for each point you report.

## Audio

Meeting audio is deleted after 7 days by the `superwhisper-audio-prune` launchd
agent (nix-configs `services.superwhisper`); the summary, notes and transcript
stay. Bryan chose this on 2026-12-09: don't keep, restore or copy recordings.
Superwhisper's own "Keep recordings for" setting deletes whole meetings,
transcript included, so leave it long.

## When it goes wrong

A meeting that seems missing, an empty transcript, or something from before
2026-12-09: read [references/troubleshooting.md](references/troubleshooting.md).
Never report a failed transcription as a meeting where nothing was said.
