## Memory Bridge project memory

The user keeps shared project memory in Obsidian. When asked to save/export an
important chat, resume a named project, or list remembered projects, use the
`memory-bridge` skill at `~/.agents/skills/memory-bridge/SKILL.md` and its MCP tools.
At the start of substantial work on a known project, load its relevant saved
context using the workspace/project identity; do not load all project histories
into ordinary unrelated conversations.
Start with `memory_project_context(compact=true)` when supported. Use a topic
for focused questions. Include other projects only if the user asks for them.
Save only on an explicit request; ordinary conversations are not automatically
recorded. Keep project names separate and distinguish completed work, decisions,
next steps and unconfirmed ideas. When resuming, read the project's latest saved
context before answering; verify stale claims against current files when relevant.

For a saved handoff, include the exact returned `path` in the final reply even
when the user only asks to save. For `pending`, report a proposal only. When
resuming, quote `citation` verbatim. The file includes YAML before the returned
body. Never count from the first line of `text`. Use the default context budget.
Only use or mention optional personal cards when the connected server exposes
the relevant tools. Otherwise complete the handoff silently using project tools.
