# Release verification

Run [the baseline checks](../CONTRIBUTING.md) in a disposable source copy.
The basic suite skips two model tests. For offline semantic checks, install
the locked semantic extra in a separate environment, set
`MEMORY_BRIDGE_TEST_MODEL` to an existing local model and enable
`HF_HUB_OFFLINE=1` and `TRANSFORMERS_OFFLINE=1`.

## Local release checks for v0.4.1

On macOS arm64 with Python 3.12.13 and uv 0.12.1, 261 tests passed with
offline multilingual E5. A clean installation passed 259 tests and skipped
the two model tests. Both runs treated Python warnings as errors. Ruff,
the CLI and stdio checks, backup and restore, and both demos passed.

The upgrade check used temporary vaults written by v0.3.1 and v0.4.0.
Each contained six notes. Sync corrected one title taken from fenced code
and reused the other five index entries. The checks covered approved
additions, unconfirmed ideas, a duplicate save after a language switch
and a link updated by the older client. Reading and repeating the save
left the Markdown files byte-for-byte unchanged.

## Earlier release checks for v0.4.0

On macOS arm64 with Python 3.12.13 and uv 0.12.1, the checkout passed
232 tests with offline multilingual E5.
A clean installation from the locked dependencies passed 230 tests and
skipped the two E5 checks. Starlette issued a deprecation warning about
its test client using httpx. Ruff, CLI and stdio smoke checks, both demos,
backup and restore, and the sample vault diagnostics passed.

The release checks covered the source ZIP, wheel and source distribution.
The v0.4.0 wheel read a temporary vault indexed by v0.3.1. After v0.3.1
reindexed a changed link, the next compact lookup recovered the new target.

## Compact context measurement

Run `uv run --locked python scripts/graph_demo.py` for a disposable Markdown
vault and a read-only stdio client. It checks the decision, next step and
linked CSV rule and example. It reports byte counts without a model.
For optional token counts, run the script with `--tokens` in an environment
with tiktoken installed. The first run may download the public tokenizer.
The bridge itself has no tokenizer dependency.

One run with tiktoken 0.14.0 and `o200k_base` measured the following text
returned by MCP. IDs and timestamps vary between runs.

| Synthetic request | Full | Compact |
| --- | ---: | ---: |
| Resume a one-session project | 448 | 136 |
| Resume a project with six sessions | 1089 | 300 |
| Read the CSV rule and example | 1436 | 264 |

The last row compares a full handoff plus two `memory_get` results with one
topic result containing all three sources. These counts exclude tool schemas,
requests, client wrappers, duplicated representations and generated answers.
They do not estimate the cost of a whole chat. Extra links can make a short
handoff longer.

## Earlier release checks for v0.3.1

On macOS arm64 with Python 3.12.13 and uv 0.12.1, a clean copy passed
181 base tests and skipped the two optional model tests. All 183 tests
passed with local multilingual E5 enabled. The regression tests cover
project filtering, equivalent Unicode spellings, conflicting Git choices,
retired sessions, registration summaries, time zones, backup recovery
and relative links.

## Earlier release checks for v0.3.0

On macOS arm64 with Python 3.12.13 and uv 0.12.1, a clean copy passed
166 base tests and skipped the two optional model tests. All 168 tests
passed with local multilingual E5 enabled. The Git tests use temporary
worktrees to cover registration consent, saved choices, uncommitted changes,
diverged history and handoffs between separate MCP processes.

## Earlier release checks for v0.2.1

On macOS arm64 with Python 3.12.13 and uv 0.12.1, the base suite passed
134 tests and skipped the two optional model tests. All 136 tests passed
with local multilingual E5 enabled. The checks cover stale or unreadable
sessions, invalid dates, multiline summaries, attachment links, citations
under a size limit and automatic vector updates after editing a note.

## Earlier release checks for v0.2.0

On macOS arm64 with Python 3.12.13 and uv 0.12.1, all 115 tests passed with
the local multilingual E5 model. The suite includes cross-language duplicate
detection, revision lookup and practice ratings. The smoke test passed with
both lexical and hybrid search, including backup, restore and diagnostics.

The stdio client
saved a synthetic decision and next step in Markdown, then retrieved them
from a new server. Rebuilding the index kept the same path, pending proposal
and history. The tests also exercise separate projects, duplicate requests
and read-only Personal OS.

## Earlier client checks for v0.1.0

Two authenticated Codex CLI sessions used the temporary server registration
and the shipped instructions, with built-in memory disabled. The first
reported the saved path. Given only the project name and a question, the
second called the project context tool and returned SQLite, CSV export and
the exact file citation. The checkpoint was unchanged.

Two Codex Desktop chats exercised the skill's CLI fallback, explicitly bound
to another disposable vault. The same handoff succeeded. Both checks used
synthetic data. Native Desktop MCP discovery with the user's active server
was outside this test. See [GitHub Actions](https://github.com/qweqwe255zxc/memory-bridge/actions/workflows/checks.yml) for CI results.

For a new release, repeat the demo with a wheel installed outside the source
tree. Compare the package path against the new environment. Inspect all source
and wheel members including metadata, then verify the README in a clean copy.
Use the [two chat prompts](../README.md) in a separate signed-in test profile.

## Regenerate the demo

Capture a fresh synthetic run in a disposable source copy. On macOS, use the
following commands. On other platforms, supply an equivalent monospaced font.

```sh
log=$(mktemp)
uv run --locked python scripts/demo.py > "$log"
uv run --no-project --with pillow==13.0.0 python scripts/render_demo.py "$log" \
  --font /System/Library/Fonts/Menlo.ttc
```

The optional renderer checks the command output before creating seven frames.
It shortens the hash in the saved path for readability. Pillow is only needed
to rebuild this GIF. Inspect each frame before publishing.
