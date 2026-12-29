# Release verification

Run [the baseline checks](../CONTRIBUTING.md) in a disposable source copy.
The basic suite skips two model tests. For offline semantic checks, install
the locked semantic extra in a separate environment, set
`MEMORY_BRIDGE_TEST_MODEL` to an existing local model and enable
`HF_HUB_OFFLINE=1` and `TRANSFORMERS_OFFLINE=1`.

## Local release checks for v0.3.1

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
