# Resume a project in a new Codex chat

Ask Codex to save a short summary when a decision is worth keeping.

> Save a checkpoint for Library. We chose SQLite for the catalog. Next, add CSV export.

In a new chat, give just the project name and your question.

> Resume Library. What did we decide and what comes next?

Check that the reply mentions SQLite and CSV export, then open the cited note.
Ask “List my Memory Bridge projects” if you forget a name. Each project has
its own history. If the name is ambiguous, clarify which project you mean.

Ordinary conversations are never saved automatically. To preserve an earlier
conversation, open it and ask for a project summary there. Registering a
project name or path does not import conversations or grant access to them.

## Install from a source copy

For a fresh setup, install uv, Python 3.12 and the Codex CLI. Run the following
from the directory containing `uv.lock`.

```sh
uv run --locked scripts/install_codex.py --setup
```

Setup creates a vault and configuration if needed. If a configuration already
exists, check which vault it selects. For a manual installation with an
existing configuration, preview the changes before applying them.

```sh
uv run --locked python scripts/install_codex.py
uv run --locked python scripts/install_codex.py --apply
codex mcp get memory-bridge
```

The installer registers the stdio process with `codex mcp add`, installs the
skill under `~/.agents/skills/memory-bridge` and adds a marked block to the
Codex profile's `AGENTS.md`. It preserves unrelated MCP settings. The local
`connection.json` binds the fallback CLI to this installation. Keep that
file out of source control. The registration applies across workspaces in
this profile. Restart Codex if tools are missing from a new chat.

Client approvals and sandbox restrictions still apply. Read
[data access](../SECURITY.md) before connecting your own vault. See the
[Codex MCP guide](https://learn.chatgpt.com/docs/extend/mcp?surface=cli)
and [skills guide](https://learn.chatgpt.com/docs/build-skills) for client setup.

## Understand a save

| Tool | Result |
| --- | --- |
| `memory_list_projects()` | Registered projects, current summaries and session counts |
| `memory_save_project(checkpoint)` | An appended checkpoint or a proposal, depending on server mode |
| `memory_project_context(project)` | The latest session for the selected project, its citation and earlier references |

The installer enables `--allow-project-writes`. A successful save returns
`saved` and the exact `path`. In default proposal mode, `pending` means the
note still needs local review. Read-only mode omits the save tool. General
edits always need review. The client must enforce the user's request to save.
The server cannot inspect the conversation to verify intent.

A checkpoint lives at
`02_Projects/<project-id>/Sessions/<content-hash>.md`. The bridge derives
both identifiers. It preserves backups and a history of changes. Repeating
the same request with the same Git snapshot reuses the saved file, even after switching languages.
If somebody edited the file, the bridge refuses to overwrite their changes.

A registration has type `project-registration`. Only a `project-checkpoint`
counts as a saved session. Resume selects one project without including other
projects or unrelated notes. It needs no embedding model or personal cards.

Project lists and resume skip archived and outdated entries. Both prefer the
most recent session over a later registration. Timestamps are compared in UTC.
Saving the same content after archiving it creates a new active checkpoint
and leaves the archived file intact. If a file in
the selected project folder could not be read, check `warnings` before using
the returned session. It may be older than the unreadable file. Run
`memory doctor` locally for file names and details.

The project list and both handoff modes warn when the latest active session
is at least `project_stale_days` old (14 by default). The warning includes
the UTC date and age in complete days. Undated sessions and dates more than
a day into the future also raise warnings. A later registration leaves the
age of the actual session unchanged. Check current evidence before resuming.

Use the returned `citation` verbatim. Line numbers start at the beginning
of the file, including YAML. In `memory_get`, the first line of `text`
corresponds to `body_start_line`. The citation covers the whole body even
when the context excerpt is truncated.

## Compact project context

Start with one call for the question at hand. These examples use the same
read tool and work in read-only mode.

| Question | MCP arguments for `memory_project_context` |
| --- | --- |
| Where did we stop? | `{"project":"Library","compact":true}` |
| Which delimiter did we choose? | `{"project":"Library","topic":"CSV delimiter"}` |
| Did another linked project use it? | `{"project":"Library","topic":"CSV delimiter","cross_project":true}` |
| Which commits came after the last save? | `{"project":"Library"}` |

```sh
memory project context Library --compact
memory project context Library --topic CSV --token-budget 1600
memory project context Library --topic CSV --cross-project
```

The installed Codex instructions prefer a compact call. Omitting all options
still returns a full handoff for existing clients. If a topic returns
`no_match: true`, report the lack of evidence and check `warnings`.
In the compact result, read `sources` in order. The first handoff can include
`updates`, `state`, `next`, `blockers`, `decisions`, `completed`, `goal` and
`unconfirmed`. Approved additions appear in `updates`, newest first. Check
them for corrections to the original state before acting on a decision.
Headings quoted inside an unconfirmed idea remain part of that idea.
Each linked source names a relationship in `via`. Its `from` points to a source
number starting at 1. Quote the exact `citation` for each fact you use. To
check an excerpt, give the path before the final `:L` to `memory_get`.

For example, set `project: Library` in the YAML of `Format.md` and mention
`[[Format]]` in the checkpoint. A brief can include the rule from that note
even if the question only matches the checkpoint. A related source from
another project includes its own `project`. Only request these connections
when the user asks for them. A related decision may apply to a different case.

The topic option searches within the project, including prior sessions marked
`historical: true`. An exact YAML `topic` match with a nonempty body takes
priority over a partial text match. Topic searches skip live Git.
An ordinary compact resume omits earlier
sessions. If configured, Git adds the relation, counts, dirty flags and up to
two review hints. Each hint refers to a physical line of the first source
and may include short commit IDs and file names. Verify these against the
repository before treating a task as complete.

Compact mode defaults to 2400 UTF-8 bytes for the serialized result, including
source paths and Git. Set `token_budget` between 512 and 16000. Check
`warnings` and `truncated` before relying on completeness. A very small budget
may require a shorter query result or a larger limit to fit a citation.
For a reproducible comparison, run `uv run --locked python scripts/graph_demo.py`.

## Local Git comparison

To register a project and check for Git, run the following command.

```sh
memory project register Library --workspace ../library --apply
```

The bridge checks the directory itself for a Git worktree, including linked
worktrees. It skips nested folders without their own repository and projects
without a workspace. The check runs after registration, including after local
approval of a pending registration. Neither `--apply` nor `approve --yes`
enables Git. An explicit yes enables the binding immediately. Enter defaults
to no. The same check applies to `scripts/register_projects.py --apply` and
new Personal OS project cards with absolute paths in `roots`.

For MCP, use `memory_save_project` with `kind="registration"` and the verified
absolute workspace in `artifacts`. If the client supports forms, answer the
Git question there. Otherwise the client receives `git_offer` and must ask
in chat before calling `memory_git_decision(offer_id, enable)`. The tool is
available only with direct project writes. A noninteractive CLI returns the
same question and ID in JSON. Use `memory project git-decision ID --enable`
or `memory project git-decision ID --decline` to answer it. A pending question
grants no access to commit history or working tree details.

Choices are local to the data directory. Reset one with
`memory project git-forget Library` and repeat the registration to choose
again. Existing session snapshots remain intact. For multiple repositories
or a manual override, add a table at the end of the local configuration
and restart the MCP client. Use the project name from `memory project list`.
Each path points to a trusted worktree root relative to the config file, or
an absolute directory. Use `"."` for the directory containing the config.

```toml
[git_repositories]
"Library" = "../library"
"Book Club" = "/path/to/book-club"
```

The same configuration applies to CLI and MCP. A session save captures
`head`, `branch` and counts of staged, unstaged, untracked and conflicted files
under `git` in YAML. A file can have both staged and unstaged changes. A
proposal captures Git when requested, even if approved later. A different
commit, branch or count produces a new checkpoint. The snapshot cannot
distinguish edits with identical counts at the same commit and branch.
Registrations do not save snapshots. A failed Git read adds a warning and
leaves the ordinary handoff available.

Run `memory project context Library` or call `memory_project_context`.
In full mode the optional top-level `git` field sits outside the Markdown byte budget.

| Field | Interpretation |
| --- | --- |
| `relation` | `same`, `ahead`, `behind` or `diverged` compares current HEAD with the saved commit, independently of local changes. |
| `saved`, `current`, `branch_changed` | Compare counts and branch names. Detached HEAD has a null branch. |
| `ahead`, `behind`, `commits` | Counts of commits unique to each side and up to five recent commits unique to current HEAD. |
| `changed_files`, `changed_files_count` | Up to 20 paths and the total size of the net file list between the two commits. |
| `working_tree`, `working_tree_truncated` | Up to 20 current changes with Git status codes, e.g. `M.` staged, `.M` unstaged, `??` untracked. Renames appear as deletion and addition. Submodules and ignored untracked files are skipped. |
| `review` | Up to ten decision or next-step lines that mention a listed file or share at least two terms with a returned commit subject. Follow each citation and verify the code before changing a plan. |

`no_baseline` means the session lacked a commit. `unborn` means the current
branch has no commit yet. `invalid_baseline`, `history_unavailable` and
`unavailable` indicate invalid saved data, missing or unrelated history, or
an inaccessible checkout. The bridge never backfills old notes. Current local
changes can predate the checkpoint. A review hint cannot establish completion.

Only configure repositories whose metadata you can share with your client.
See [data access](../SECURITY.md). Remove a mapping and restart the client
to stop live comparisons. Existing snapshots remain in their Markdown notes.

## Diagnose a handoff locally

```sh
uv run --locked memory project list
uv run --locked memory project context Library
```

To test writes in a disposable vault, save this example as `checkpoint.json`.

```json
{
  "project": "Library",
  "summary": "Selected catalog storage",
  "source": "local:example",
  "decisions": ["Use SQLite"],
  "next_steps": ["Add CSV export"]
}
```

```sh
uv run --locked memory project save --file checkpoint.json --apply
```

See [ProjectCheckpoint](../src/memory_bridge/projects.py) for the full schema.
Use `goal`, `completed`, `blockers`, `artifacts` and `unconfirmed` to separate
facts, plans and open questions. Keep credentials and other projects' data
out of the payload.
