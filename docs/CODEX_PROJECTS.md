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
the same request reuses the saved file, even after switching languages.
If somebody edited the file, the bridge refuses to overwrite their changes.

A registration has type `project-registration`. Only a `project-checkpoint`
counts as a saved session. Resume selects one project without including other
projects or unrelated notes. It needs no embedding model or personal cards.

Project lists and resume skip archived and outdated entries. If a file in
the selected project folder could not be read, check `warnings` before using
the returned session. It may be older than the unreadable file. Run
`memory doctor` locally for file names and details.

Use the returned `citation` verbatim. Line numbers start at the beginning
of the file, including YAML. In `memory_get`, the first line of `text`
corresponds to `body_start_line`. The citation covers the whole body even
when the context excerpt is truncated.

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
