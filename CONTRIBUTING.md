# Contributing

Use Python 3.12 and uv in a fresh checkout. Run these checks from the root.

```sh
uv sync --locked
uv run --locked ruff check src tests scripts integrations
uv run --locked pytest -q
uv run --locked python scripts/smoke.py
uv run --locked python scripts/demo.py
uv run --locked python scripts/graph_demo.py
uv build
```

Use a temporary home, vault and data directory for integration tests. Clear
`MEMORY_BRIDGE_CONFIG`, `MEMORY_BRIDGE_VAULT` and `PYTHONPATH`. Use a separate
Codex profile for installer tests. Keep all examples synthetic. Add a regression
test for each fix and report any skipped checks. Keep the lockfile unchanged
unless a dependency change is intentional.

Inspect both archives before distribution. Keep actual profiles, local notes,
model weights, backups and credentials out of the source tree. The project
is distributed under the [MIT license](LICENSE).

## Commit privacy

Check both `git var GIT_AUTHOR_IDENT` and `git var GIT_COMMITTER_IDENT` locally.
Set `git config --local user.email` to your own GitHub noreply address from
[Email settings](https://github.com/settings/emails). Enable email privacy
and push blocking there. Review author and committer fields for all outgoing
commits, including commits created by integrations. Avoid pasting the output
into issues or CI logs.
