# Meeting notes troubleshooting

## Where things are

- Superwhisper's app folder is `~/Library/Superwhisper` (moved out of the
  iCloud-synced `~/Documents` on 2026-12-09; its `appFolderDirectory`
  preference). Each recording is `superwhisper/recordings/<epoch>/` with
  `meta.json` (summary, notes, transcript) and, for 7 days, `output.ogg`.
- Database: `~/Library/Application Support/superwhisper/database/superwhisper.sqlite`.
  Superwhisper adds any recording folder on disk that the database lacks when it
  launches, and drops database rows whose folder is gone.
- `superwhisper doctor` prints the database path, counts and app version.
- The audio prune logs to `/tmp/superwhisper-audio-prune.log`.

## A meeting seems missing

1. List the day: `superwhisper meetings --since <day> --before <next day>`.
   Titles come from the calendar event, or from Superwhisper's or Hex's guess
   when there was none ("Meeting — 11:02 AM", "Google Meet call — 12:03 PM").
2. Search attendees or words instead of the title.
3. Known gaps: the 2026-11-04 Milestone Planning was never transcribed. The
   2026-11-03 P&D Huddle exists only as a transcript recovered from Hex's audio
   ("P&D Huddle (re-transcribed)"). The 2026-11-12 P&D Huddle has no speech.
4. Report it as "not found in Superwhisper" with what you checked, never as
   "not recorded".

## The archive from the 2026-12-09 migration

`~/Archives/meeting-migration-2026-12-09/` on Studio (mode 700) holds what
existed before the move: Hex's data and Markdown exports, Superwhisper's
folders and database, `~/granola-export` (the 138 Granola meetings as exported
on 2026-10-23) and `~/sw-export`. `_scripts/hex_to_superwhisper.py` built the
imported meetings; `staging.report.json` beside its staging output maps each
Hex id to its Superwhisper folder. Hex itself is uninstalled. Read the archive
only to answer a question Superwhisper can't, under the same privacy rules.

Meeting audio older than 7 days, and all of Hex's audio, was deleted from it on
2026-12-09; transcripts, notes and summaries were kept. Its remaining audio is
dictation (Superwhisper's own `output.ogg` files), not meetings.

## An empty transcript

An empty transcript usually means transcription failed, not that nobody spoke.
While the audio still exists (7 days), it can be re-transcribed: send
`output.ogg` through `superwhisper transcribe <file>` (needs the running app and
Pro) or `whisper-cli` locally, and give Bryan the result. Never write into a
recording's `meta.json` without his OK; back it up first if he agrees.
