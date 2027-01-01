# Memory Bridge

[![Checks](https://github.com/qweqwe255zxc/memory-bridge/actions/workflows/checks.yml/badge.svg)](https://github.com/qweqwe255zxc/memory-bridge/actions/workflows/checks.yml)
[![MIT](https://img.shields.io/badge/license-MIT-31564b)](LICENSE)

[Download v0.4.1](https://github.com/qweqwe255zxc/memory-bridge/releases/tag/v0.4.1) · [Русская версия](README.ru.md) · [Verification](docs/VERIFICATION.md) · [Data access](SECURITY.md)

Save a decision in one Codex chat and pick up the same project in another.
The handoff is an ordinary Markdown file you can open in Obsidian or any text editor.

| Chat | Example request | Expected result |
| --- | --- | --- |
| First | “Save a checkpoint for Demo. We chose SQLite. Next, add CSV export.” | One Markdown note and its path when project writes are enabled. |
| New | “Resume Demo. What did we decide and what's next?” | SQLite, CSV export and a reference to the same note. Reading adds no checkpoint. |

The local demo needs no model, API key, account or running Obsidian app.
A live chat needs an authenticated Codex client.

![Two MCP processes save and restore Demo from a single Markdown note](docs/demo.gif)

## Get the source

Download the [source kit](https://github.com/qweqwe255zxc/memory-bridge/releases/download/v0.4.1/Memory-Bridge-source.zip)
or clone the repository.

```sh
git clone https://github.com/qweqwe255zxc/memory-bridge.git
cd memory-bridge
```

## Install for Codex in one command

Use a fresh source copy on macOS with uv, Python 3.12 and the Codex CLI on PATH.
In the directory containing `uv.lock`, run

```sh
uv run --locked scripts/install_codex.py --setup
```

This installs locked dependencies, creates `MemoryVault/` and
`memory-bridge.toml` if needed, indexes notes and connects Codex with direct
project saves enabled. Keep the directory in place. Check the printed vault
path and restart Codex to try the two prompts above. A successful save should
include the file path. Resume should include a file citation.

An existing config selects the vault on repeat runs. Setup stops before
registering a different server, overwriting an unrelated skill binding or
adopting a nonempty vault without a config. Clear `MEMORY_BRIDGE_VAULT` and
`MEMORY_BRIDGE_CONFIG` overrides first. To try the protocol without connecting
to Codex, run the demo below instead.

## Run the demo

Use a fresh source directory with Python 3.12 and uv. Local checks used macOS
on Apple Silicon. Other systems have not been verified. The first dependency
install needs a package source or a populated uv cache.

From the directory containing `pyproject.toml` and `uv.lock`, run

```sh
uv run --locked python scripts/demo.py
```

This command starts a writable MCP server, saves Demo, shuts it down
and starts a read-only server. It checks the note and citation. Both steps print
“Use SQLite” and “Add CSV export”. The last line confirms the result.

```text
PASS   2 MCP processes   /   1 note   /   no changes on read
```

The demo deletes its temporary vault on exit. Use the steps below for persistent memory.

## Compact project context

Try a short resume or a focused question on the sample vault in this checkout.

```sh
uv run --locked memory --config examples/memory-bridge.example.toml project context Example --compact
uv run --locked memory --config examples/memory-bridge.example.toml project context Example --topic SQLite
uv run --locked python scripts/graph_demo.py
```

The local SQLite graph follows Obsidian links and backlinks between project
notes. It also connects shared topics, tags, files and saved commits. Set
`project` in the note's YAML to group your own notes with saved sessions.
The graph works without Git, a model or an Obsidian plugin.

The default compact limit covers 2400 UTF-8 bytes of result text including
citations and Git hints. A topic selects compact mode and skips live Git.
Other projects require `--cross-project`. Omit all three options for the full
handoff and history. See [compact project context](docs/CODEX_PROJECTS.md#compact-project-context).

Read `updates` first for approved additions to the saved state. They appear
newest first. A heading inside an unconfirmed idea stays with that idea.

Codex starts with compact context when using the updated instructions.
After 14 days the last saved session carries a freshness warning. Adjust
`project_stale_days` in the configuration file to change that interval.
A topic miss returns an empty source list with `no_match`. Weak semantic
results are filtered before ranking. See [search settings](docs/ARCHITECTURE.md#search).

Run `uv run --locked memory doctor` to see disconnected notes, ambiguous
links and duplicate text in the `graph` section. These findings are advisory.
The check leaves notes and existing index entries intact.

## Connect Codex manually with a preview

Install the Codex CLI separately. Keep the source directory in place. The
installer and skill templates ship in the source kit. The wheel provides the
Python package, `memory` and `memory-bridge`, including the stdio server.

1. Choose a clean profile and an empty vault. Check the directory for an existing
   `memory-bridge.toml` first. Initialization preserves an existing config, which
   may point elsewhere. Clear overrides in the shell and in the client environment.
2. Run the following in a fresh source copy. Review the paths in the preview.

```sh
unset MEMORY_BRIDGE_CONFIG MEMORY_BRIDGE_VAULT PYTHONPATH
uv run --locked memory init ./MemoryVault
uv run --locked memory index
uv run --locked python scripts/install_codex.py
```

3. If the preview matches your intended profile, register the server.

```sh
uv run --locked python scripts/install_codex.py --apply
codex mcp get memory-bridge
```

4. Start two new chats in that profile and try the requests above. In the
   second chat, give only the project name and the question. Check the returned
   path against the note under `MemoryVault/02_Projects/`. You can also inspect
   saved projects from the source directory with `uv run --locked memory project list`.

The installer registers the executable from the selected environment. It updates
a marked block in `AGENTS.md` under `CODEX_HOME` (default `~/.codex`) and installs
the skill under `~/.agents/skills/memory-bridge`. Changing only `CODEX_HOME`
still shares that skill directory. Use a separate home for isolated testing.
Review any existing skill before installation. Reinstall after moving the
project or replacing the environment. Remove an old registration first.

## Storage and permissions

```text
Codex / MCP client  <--- stdio --->  Memory Bridge  <-->  Markdown vault
                                          |                  |
                                          |                  +--> Obsidian
                                          +-- index.sqlite3  (rebuildable)
                                          +-- state.sqlite3  (proposals and history)
                                          +-- backups/       (unencrypted ZIP files)
```

A checkpoint lives at `02_Projects/<project-id>/Sessions/<content-hash>.md`.
Identical requests with the same Git snapshot reuse that file. Resume selects the latest checkpoint in
the named project. Earlier sessions remain available as history. No automatic
chat import or continuous conversation capture is provided.

The default data folder is `$XDG_DATA_HOME/memory-bridge/<vault-hash>` or
`~/.local/share/memory-bridge/<vault-hash>`. You can set `data_dir` outside the
vault. Relative paths in TOML start at the config directory. An explicit
`--vault` wins over `MEMORY_BRIDGE_VAULT`, which wins over the config.
Use a separate data directory for each vault. Keep the state database.

| MCP launch | Behavior |
| --- | --- |
| `memory mcp --read-only` | No save, update or proposal tools. Local indexes can still refresh. |
| `memory mcp` | New changes are proposals. A `pending` result has no saved note. |
| `memory mcp --allow-project-writes` | The installer uses this mode. Project saves can append notes directly. General edits still need review. |

Keep optional Personal OS disabled for the demo. To expose its queries, set
`personal_os = true` in the TOML file and restart the server. Its record tool
also needs `personal_writes = true` and project writes. Read-only mode takes
precedence. Personal OS dates use Moscow time.

## Compare a project with local Git

Ask Codex to register Library in the current
workspace or use the CLI.

```sh
memory project register Library --workspace ../library --apply
```

When the directory is a Git worktree root, the bridge asks whether to enable
Git. Declining keeps the project registered. Projects without Git skip the
question. To reset the choice, run `memory project git-forget Library`.

Alternatively, add a trusted repository at the end of `memory-bridge.toml`
and restart the MCP client. Manual configuration takes precedence.

```toml
[git_repositories]
"Library" = "../library"
```

Save and resume Library as usual. The next session records the commit, branch
and counts of local changes. Resume compares that snapshot with the current
checkout. Older sessions still work. See the [Git handoff guide](docs/CODEX_PROJECTS.md#local-git-comparison)
for the returned fields and privacy tradeoffs.

## Language

English is the default for new notes, templates and Personal OS views. Use
`memory init ./MemoryVault --language ru` for Russian templates, or set
`language = "ru"` in **memory-bridge.toml** and restart the server. Existing
notes keep their text and paths. You can search English and Russian in either
mode. See [project handoffs](docs/CODEX_PROJECTS.md), [client setup](docs/CLIENTS.md)
and [storage and search](docs/ARCHITECTURE.md).

## Disconnect

Run `codex mcp remove memory-bridge` in the same profile. Check that
`codex mcp get memory-bridge` no longer finds the server and restart the
client. This removes the MCP registration. The skill can still use its CLI
fallback. To remove that integration too, remove only the Memory Bridge block
between its start and end comments in the profile's `AGENTS.md` and move the
installed `~/.agents/skills/memory-bridge` directory aside. Preserve unrelated
settings, your vault, configuration and data folder. Reapply the installer
with the same configuration to reconnect.

For development see [CONTRIBUTING.md](CONTRIBUTING.md). For CLI examples,
optional local search, backups and recovery see [the architecture guide](docs/ARCHITECTURE.md).


## License

[MIT](LICENSE). The release contains the bridge, tests, integrations and
synthetic examples. Model weights are separate.
