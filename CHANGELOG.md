# Changelog

## 0.4.1 · 2027-01-02

- Keep headings inside unconfirmed ideas out of decisions and Git review
  hints. Show approved additions in `updates`, newest first, on compact resumes.
- Reuse unambiguous custom project IDs when saving. Group plain notes in
  a registered project folder with their owner in the project list.
- Let nonempty notes supply context when a project card is empty. Ignore
  headings in fenced code when resolving links and repair stale indexed titles.
- Check versions and identifiers across chunk boundaries. Give exact YAML
  topics priority over partial text matches.
- Use Node.js 24 actions in CI and include httpx2 in the test environment.

## 0.4.0 · 2027-01-01

- Add compact project context and focused topic lookup to CLI and MCP.
  The compact budget includes citations, source relationships and Git hints.
- Index Obsidian links and shared topics, tags, files and commits in SQLite.
  Existing indexes gain links on the next sync and retain unchanged embeddings.
- Keep other projects out of the brief unless the caller requests linked
  evidence across projects. Add a reproducible demo with synthetic notes.
- Filter weak semantic results before ranking and require literal matches for
  versions and standalone identifiers. Topic lookups can report no match.
- Warn on old project checkpoints and prefer compact resumes in Codex.
- Report isolated notes, ambiguous links and duplicate bodies in `memory doctor`.
- Repair graph links after a pre-graph client refreshes a note. Keep the
  selected session consistent across resumes, including when a newer copy
  exists outside the project folder. Preserve exact matches in short excerpts.

## 0.3.1 · 2026-12-29

- Match complete project names and IDs in search. Handle equivalent Unicode
  spellings consistently in project history, Personal OS and local Git bindings.
- Compare session timestamps in UTC. Keep the latest session summary visible
  after registration. Saving retired content again creates an active checkpoint
  without changing the archived file.
- Restore empty vaults and preserve literal backslashes in POSIX filenames
  using a version 2 manifest when needed. Verification and restore now apply
  the same checks to archive paths.
- Resolve relative Markdown wikilinks in `doctor` against visible note paths.

## 0.3.0 · 2026-12-29

- Detect Git worktrees during project registration and ask before enabling
  comparisons. Remember the choice locally for each project.
- Bind projects to trusted local Git worktrees. Save the commit, branch and
  working tree counts with a session. On resume, compare history, inspect
  local changes and find decisions and next steps to review.

## 0.2.1 · 2026-12-28

- Skip archived and outdated sessions when resuming a project. Warn when an
  unreadable project file may hide a newer session.
- Preserve Markdown separators in multiline summaries. An invalid YAML date
  now affects only the note containing it.
- Keep citations from distinct files with identical passages. Fit large
  sources into topic context by dropping metadata or quoting a shorter excerpt.
- Fill missing vectors during search when a local model is configured.
  `memory doctor` reports how many indexed chunks still need vectors.
- Resolve Obsidian links to attachments by name or path without indexing
  attachment contents.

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
