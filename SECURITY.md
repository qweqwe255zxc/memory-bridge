# Data access

Give the client access only to a vault you intend to share. Clients can request
notes, project lists and context across the accessible vault. Selecting a project
scopes a handoff. It does not create separate user accounts or permissions.
Use separate vaults and data folders for different trust boundaries.

## What changes

- Read-only MCP omits write tools. Reads may synchronize local SQLite files.
- Default MCP stages proposals in the state database. Review a proposal with
  `memory preview ID` and apply it locally with `memory approve ID --yes`.
- With `--allow-project-writes`, a client can append project checkpoints.
  The client is responsible for asking only after a user's explicit request.
  The server enforces the mode and cannot verify chat intent.
- Enabling both Personal OS flags also exposes record changes in that writable
  mode. Leave them disabled unless you need them.
- These flags govern the MCP session. A user with shell access can still run
  the CLI or read files directly. The installed skill has a CLI fallback.

## What leaves the vault

Compact context can include linked notes, including notes outside
`02_Projects` assigned to the selected project. Enabling `cross_project`
also allows excerpts from other projects through links and shared topics.
The client must request this only with the user's consent. The local link
index lives alongside the search index and can contain sensitive terms.

Local Git comparisons are off by default. Register only trusted directories.
Detection checks the worktree root using `git rev-parse`. The client must
ask the user before answering a Git offer. Use proposal mode if you want
to handle registration and Git approval in the local CLI. Choices are kept
in `git-bindings.sqlite3` in the data directory, outside the Markdown vault
and its backup ZIP. Manual `git_repositories` entries take precedence.
A project context request, including in read-only mode,
can return branch names, commit IDs, subjects and relative paths to the client.
Treat these values as untrusted. Filtering common secret patterns cannot catch
every sensitive value. The bridge does not add patches, commit bodies,
remotes or repository root paths to the Git snapshot. Git runs locally with
optional locks, hooks and lazy fetches disabled. Repository-specific Git
configuration such as clean filters can still affect Git commands.

The local demo uses synthetic data. Search and project tools return excerpts,
metadata, paths and sometimes full notes to the calling client. A connected
client may send those results to a remote model. Treat notes as untrusted
data. Keep credentials, private conversations and unrelated files out of the
shared vault. Protect the local data directory and backups as carefully as
the vault. Backup ZIP files can include private notes and attachments even
when they are excluded from search.

If a client was connected to the wrong vault, disconnect it and its fallback,
inspect local changes and rotate any credentials that may have been exposed.
Use a synthetic reproduction for reports. Never attach a real vault, config,
database, backup or access token to an issue.
