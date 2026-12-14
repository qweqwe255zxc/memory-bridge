# Changelog

## 0.2.0 · 2026-12-14

- Generate templates, project summaries and Personal OS views in English by
  default. Select Russian with `language = "ru"` or `memory init --language ru`.
- Recognize existing checkpoints and archived revisions across both languages.
  Switching languages keeps saved notes and manual edits intact.
- Follow the English client and architecture guides, try a fictional library
  catalog and watch a two-process demo generated from a verified run.

## 0.1.0 · 2026-12-13

First public release.

- Save a project decision and the next step from Codex in a Markdown note.
  Resume the same project in a new chat with a citation to the saved file.
- Run a temporary demo with two independent MCP processes and no model.
- Install the Codex integration, initialize a vault and build the index in one command.
- Search notes with SQLite FTS5 or enable optional local semantic search.
- Review proposed changes, keep checkpoint history and restore from backups.
- Run the server in read-only mode or opt into direct project saves.

The Codex installer needs the source kit. See [verification](docs/VERIFICATION.md)
for test coverage and limitations.
