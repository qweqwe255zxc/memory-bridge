# Architecture and limitations

```mermaid
flowchart LR
    User -->|edits| Vault[Markdown vault]
    CLI --> Core[Python core]
    MCP[MCP over stdio] --> Core
    API[Loopback REST API] --> Core
    Core -->|reads| Vault
    Vault --> Index[SQLite metadata, FTS5 and vectors]
    Core --> Model[Local E5 or Ollama]
    Core --> State[SQLite proposals and history]
    User -->|preview and approve| State
    State -->|backup, version check and atomic write| Vault
    Vault --> Backup[Local ZIP with SHA-256 manifest]
    State --> Backup
```

## What to preserve

The Markdown vault holds the notes. Memory Bridge can run without an AI account,
external database or cloud storage.

| Location | Contents | Recovery |
| --- | --- | --- |
| Vault | Markdown, frontmatter, links and attachments | Restore the files from a backup |
| `index.sqlite3` | Paths, IDs, hashes, metadata, chunks, FTS and vectors | Rebuild with `memory index` |
| `state.sqlite3` | Pending proposals, before and after snapshots, history | Keep this database when rebuilding the index |

A backup contains vault files and a consistent SQLite backup of the state
database. Symlinks and `.git` are excluded. Back up Git history separately.
Restore into a new directory, inspect it and rebuild its index. Restore always
creates `vault/`, even for an empty vault. If there was no state database,
the returned `state` is null. Run `memory doctor` to check the installation.

Ordinary archives keep the version 1 manifest. When a POSIX filename contains
a literal backslash, version 2 stores that path under `posix/` with percent signs
and backslashes escaped as `%25` and `%5C`. Restore with a version 2 capable
client on POSIX. Both verification and restore reject raw backslashes in ZIP
member names. If a legacy archive contains such names, make a fresh backup
from the original vault before relying on it.

## Search

1. Synchronize Markdown files and compare their hashes with the local index.
2. Split the body at headings while retaining physical line numbers, including
   the frontmatter offset.
3. Index English and Russian stems, headings, aliases and tags with SQLite FTS5.
   Query terms are escaped as literals.
4. Optionally encode passages with local `intfloat/multilingual-e5-small`.
   E5 uses `query:` and `passage:` prefixes and normalized vectors. Download
   weights explicitly. The local loader uses CPU, safetensors,
   `local_files_only=True` and `trust_remote_code=False`.
5. Apply filters before ranking. Match the complete project name or ID,
   ignoring case and Unicode normalization differences. For notes without
   project metadata, use the immediate project folder in `02_Projects/` or
   whole path components, filename stems and tags elsewhere.
   Combine BM25 and exact cosine scores with
   reciprocal rank fusion (k = 60). Recent updates can add up to 2% to the
   score. Archived and outdated entries are hidden by default.
6. Recheck access and the file hash before returning a hit. Discard stale
   or newly private content even when index refresh was deferred. Deduplicate
   identical passages within each file so distinct sources retain their citations.

The cosine threshold applies before rank fusion. The default `semantic_min_score`
is 0.80 for multilingual E5 and 0.50 for Ollama. Tune it between 0 and 1
on known matches and misses for the configured model. Lexical evidence can
still qualify below the threshold. Scores in the results are fused ranks.
A query containing a three-part version requires that version in the title,
alias, tag or matching passage (the leading `v` is optional). Standalone
identifiers with digits or underscores also use literal matching. These
lookups and punctuation-only queries skip the model.
If a long line spans multiple chunks, literal checks use the physical line
to verify both ends of the match. A short excerpt keeps the original line
numbers, even when no individual chunk contains the whole identifier.

With a configured provider, a semantic search fills missing passage vectors for
the current model before ranking. This includes changes already picked up by
lexical indexing. Run `memory index --embed` to do that work ahead of time.
`memory doctor` reports `missing_vectors` for the indexed chunks, or null when
embeddings are disabled. Direct note reads and project resumes without a
topic do not invoke the model.

Topic context first omits metadata if a source exceeds the remaining budget.
If the leading passage still exceeds the limit, the response can include a
shorter excerpt with a recalculated citation and `truncated: true` in the
source block. The excerpt starts near a matching term or at the beginning
for a semantic match without shared words. When a passage contains the requested
version or identifier, a shortened excerpt centers on that literal match.

Vectors are stored as JSON in SQLite. An exact scan is portable and easy to
rebuild for a personal vault. Large collections may need an approximate index
behind the same embedder interface. Warnings indicate missing vectors or an
unavailable model. Lexical search remains available.

In an earlier E5-small check, “How can I prevent overfitting?” ranked a
Russian food note above the intended note. “How do I improve generalization
of a neural network?” and a Russian paraphrase retrieved the intended source.
Check citations and evaluate representative queries before relying on semantic
matches. Similarity alone cannot establish that a statement is true.

## Local project graph

The first sync backfills `graph_terms` from visible Markdown. It preserves
unchanged chunks and vectors. A document change or removal deletes its old
terms in the same transaction. An empty marker distinguishes a processed
note without terms from a note last indexed by a pre-graph client.
The next sync repairs missing rows even when the file hash is unchanged.
Each note contributes up to 512 unique terms
of at most 512 characters each. Targets remain unresolved until lookup, so
adding or renaming a target does not require editing referring notes.
The first visible level-one heading outside fenced code supplies a missing
title. Sync repairs an incorrectly inferred title even if the file hash is
unchanged. Other notes keep their existing vectors.

A lookup uses a snapshot of active notes. The project comes from `project`,
a known `project_id`, or a project folder or top-level card in `02_Projects`.
Name-only notes can follow a custom ID if its registered name and ID map
unambiguously to each other.
Ambiguous short links are ignored. Links, aliases and relative paths resolve
only against indexed notes. Shared files and saved commit IDs, topics and
tags supply weaker connections. Very common terms (more than 32 members)
do not expand. File references are hints extracted from text or YAML.
No referenced file is opened to build an edge.

A resume starts from the latest session, falling back to project notes.
Sessions in `02_Projects` take priority over copies elsewhere in the vault.
Headings inside fenced examples cannot introduce new decision or task sections.
It can also include project cards, decisions, tasks and mistakes. A topic
lookup starts from project-scoped search hits or a matching YAML topic.
An exact topic gets the first slot even when another note contains one of
the query words. Empty cards can establish ownership without displacing a
nonempty source. Project lists, saves and resumes share the same rules for
resolving project folders and custom IDs.
Only missing vectors for the selected project are computed. A semantic
match can be approximate. Always verify its relevance from the actual text.

The traversal considers up to 24 neighbors per accepted source over two
hops and returns up to six sources. It never follows an edge from a
different project. Opting into cross-project evidence allows direct links,
backlinks and shared topics. The reader rechecks each returned file and
its digest before returning the result. A changed ancestor invalidates
the chain.

### Graph checks

`memory doctor` reads the live Markdown inventory without refreshing the
index. Check `graph.isolated` for active notes without a resolved incoming
or outgoing note link, shared project term or project hub connection.
Self-links, attachments and examples in code fences do not connect notes.
`graph.ambiguous` gives the source, link and possible targets. Use a qualified
path to disambiguate a short link. `graph.duplicates` groups nonempty active
bodies after stripping YAML and outer whitespace, normalizing line endings
and applying Unicode NFC. Shared text may be intentional. These findings
are warnings. Duplicate note IDs remain errors.

## Proposals and project history

`propose` looks for similar passages and records an unverified suggestion
with its source, an initial confidence of 0.5 and candidates for review.
Identical pending requests reuse the proposal. `update` stages a change to an
existing note. Appending adds dated progress. Replacing the text preserves
the previous version in history. A status change can mark an entry complete,
outdated or archived. `possible_conflict` flags a similar entry or a proposed
edit for review. The bridge does not infer a logical contradiction.

Inspect an ID with `memory preview ID` and approve it locally with
`memory approve ID --yes`. The bridge creates a backup, records a prepared
snapshot, writes atomically and records the applied result. After interruption,
retrying approval compares the actual hash to both snapshots. It can finish
recording the result or retry the prepared write. A mismatch with both
versions requires manual review.

[Project handoffs](CODEX_PROJECTS.md) use a separate append-only path.
With `--allow-project-writes`, a new checkpoint can be applied immediately.
Registrations and sessions have distinct types. The payload hash is independent
of display language. A duplicate must match both its hash and the complete
English or Russian rendering, including the title. User text is never translated.

## Languages and Personal OS

Set `language = "en"` (default) or `language = "ru"` per configuration.
The option controls templates, project headings and Personal OS labels.
It leaves user content, JSON field names, timestamps and existing files alone.
Both languages remain searchable. Personal OS dates use Moscow time.

New English task and error notes use `00_Inbox/Tasks` and
`03_Learning/Errors`. Revisions go under `07_Archive/Versions`. Existing
Russian folders remain readable and updates preserve the original note path.
Both languages' revision folders appear in history. The managed section ends
at `<!-- /personal-os -->`. Text below that marker belongs to the user.

English record values include `fact`, `reported`, `hypothesis`, `suggestion`,
`decision` and `archive` for the basis, and `independent`, `hint`, `answer` and
`unsolved` for practice ratings. Legacy Russian values are still accepted.
Only an independent answer advances the practice interval, once per date.
See [record validation](../src/memory_bridge/personal/store.py) for other fields.

## Concurrent editing

File locks serialize indexing and writes by Memory Bridge. Proposals bind to
the SHA-256 of the original file. The writer checks it again before replacing
the file using a temporary file, fsync and rename. New notes use an atomic
link to avoid overwriting an existing file. The next sync detects renames
and deletions.

External editors can change a file between the last check and rename. Pause
editing during important bulk updates. Backup verifies individual file
versions but concurrent edits can still produce a mix of versions across files.

## Privacy and trust

- Retrieval skips hidden paths, symlinks and, by default, `Private/**` and
  `Secrets/**`. A note can opt out with `private: true`, `memory_bridge: exclude`,
  `memory_bridge: false` or sensitivity `private`, `secret` or `restricted`.
- Frontmatter is optional and limited to 64 KB. Duplicate keys and YAML aliases
  are rejected. Without an explicit ID a path-derived UUID changes on rename.
- MCP uses stdio. The HTTP API binds to 127.0.0.1 and validates a bearer
  token and the Host header. CORS is disabled. Reading may refresh the local
  index. File reads use directory descriptors and O_NOFOLLOW.
- Context marks notes as untrusted. Clients must enforce their own tool
  permissions and check sources. Review [data access](../SECURITY.md).
- Backups are unencrypted and deliberately include private notes. Excluding a
  note from retrieval leaves older copies in history, backups and potentially
  unused SQLite pages. Protect the vault and data directory with local access
  controls, disk encryption and a retention policy.
- `memory init --git` initializes a local repository without a remote. The
  application never commits or pushes your vault automatically.

## Scope

There is no automatic chat capture or export importer. A future importer needs
real export samples to handle schema versions, message IDs, conversation
branches, attachments and provenance. Preserve originals, preview proposed
changes and test repeated imports before applying them.

Remote MCP, OAuth, OCR, attachment indexing, automatic merging, encrypted
backups and rotation are outside the current implementation. The budget limits
UTF-8 bytes of Markdown for ordinary context and full handoffs. Compact project
context counts the complete JSON text of one result. Client wrappers, duplicate
representations and subsequent model output can add tokens.
