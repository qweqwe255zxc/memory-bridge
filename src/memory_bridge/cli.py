from __future__ import annotations

import argparse
import json
import os
import sqlite3
import sys
import time
import zipfile
from pathlib import Path

from . import git_bindings
from .backup import Backups
from .config import load_settings
from .diagnostics import doctor
from .index import MemoryIndex
from .initialize import initialize_vault
from .models import SearchFilters
from .projects import ProjectCheckpoint, Projects
from .proposals import Changes, Proposals


def emit(value: object) -> None:
    if hasattr(value, "model_dump"):
        value = value.model_dump(mode="json")
    print(json.dumps(value, ensure_ascii=False, indent=2, default=str))


def parser() -> argparse.ArgumentParser:
    root = argparse.ArgumentParser(description="Local Obsidian memory for any AI client")
    root.add_argument("--config", type=Path)
    root.add_argument("--vault", type=Path)
    commands = root.add_subparsers(dest="command", required=True)
    init = commands.add_parser("init", help="Create vault structure without overwriting files")
    init.add_argument("path", nargs="?", type=Path, default=Path("MemoryVault"))
    init.add_argument("--language", choices=("en", "ru"), default="en")
    init.add_argument("--git", action="store_true")
    index = commands.add_parser("index", help="Incrementally synchronize Markdown and FTS")
    index.add_argument("--embed", action="store_true")
    search = commands.add_parser("search")
    search.add_argument("query")
    search.add_argument("--limit", type=int, default=8)
    search.add_argument("--tag", action="append", default=[])
    for key in ("category", "project", "source", "updated-after", "updated-before"):
        search.add_argument("--" + key)
    search.add_argument("--include-archived", action="store_true")
    get = commands.add_parser("get")
    get.add_argument("note_id")
    context = commands.add_parser("context")
    context.add_argument("topic")
    context.add_argument("--token-budget", type=int, default=3000)
    context.add_argument(
        "--write-ai-context",
        action="store_true",
        help="Explicitly replace generated 99_System/AI_Context.md after backup",
    )
    propose = commands.add_parser("propose", help="Stage a fact for human review")
    propose.add_argument("text")
    propose.add_argument("--title")
    propose.add_argument("--tag", action="append", default=[])
    propose.add_argument("--source", required=True)
    update = commands.add_parser("update", help="Stage changes; does not modify notes")
    update.add_argument("note_id")
    update.add_argument("--changes", required=True, help='JSON, e.g. {"append":"Added CSV export"}')
    update.add_argument("--source", required=True)
    proposals = commands.add_parser("proposals")
    proposals.add_argument("--status", default="pending")
    for name in ("preview", "approve", "reject"):
        command = commands.add_parser(name)
        command.add_argument("proposal_id")
        if name == "approve":
            command.add_argument(
                "--yes", action="store_true", help="Confirm after reviewing memory preview ID"
            )
    history = commands.add_parser("history")
    history.add_argument("proposal_id", nargs="?")
    commands.add_parser("conflicts")
    commands.add_parser("projects")
    project = commands.add_parser(
        "project", help="Save/resume project handoffs from important chats"
    )
    project_commands = project.add_subparsers(dest="project_command", required=True)
    project_commands.add_parser("list")
    register = project_commands.add_parser("register", help="Register a project without a session")
    register.add_argument("project")
    register.add_argument("--workspace", type=Path, help="Local project directory")
    register.add_argument("--apply", action="store_true", help="Register now, not Git consent")
    decision = project_commands.add_parser("git-decision", help="Answer a pending Git question")
    decision.add_argument("offer_id")
    answer = decision.add_mutually_exclusive_group(required=True)
    answer.add_argument("--enable", dest="enable", action="store_true")
    answer.add_argument("--decline", dest="enable", action="store_false")
    forget = project_commands.add_parser("git-forget", help="Remove a local Git choice")
    forget.add_argument("project")
    project_context = project_commands.add_parser("context")
    project_context.add_argument("project")
    project_context.add_argument("--token-budget", type=int, help="Conservative UTF-8 byte limit")
    project_context.add_argument(
        "--compact",
        action="store_true",
        help="Short handoff and related notes, 2400 bytes by default",
    )
    project_context.add_argument("--topic", help="Focus on this topic and its links (compact)")
    project_context.add_argument(
        "--cross-project",
        action="store_true",
        help="Allow linked sources in other projects (compact)",
    )
    project_save = project_commands.add_parser("save")
    project_save.add_argument("--file", type=Path, required=True, help="JSON project checkpoint")
    project_save.add_argument(
        "--apply", action="store_true", help="Explicitly save this checkpoint"
    )
    recent = commands.add_parser("recent")
    recent.add_argument("--limit", type=int, default=10)
    personal = commands.add_parser(
        "personal", help="Personal OS JSON request, read-only by default"
    )
    personal.add_argument("action")
    personal.add_argument("--json", default="{}", help="JSON object or - for stdin")
    personal.add_argument("--apply", action="store_true")
    commands.add_parser("backup")
    restore = commands.add_parser("restore", help="Verify and restore to a NEW directory")
    restore.add_argument("archive", type=Path)
    restore.add_argument("destination", type=Path)
    commands.add_parser("doctor")
    mcp = commands.add_parser("mcp", help="Start MCP over stdio (no listening port)")
    mcp.add_argument("--read-only", action="store_true")
    mcp.add_argument(
        "--allow-project-writes",
        action="store_true",
        help="Allow append-only project saves after an explicit request in chat",
    )
    serve = commands.add_parser("serve", help="Start read-only authenticated API on loopback")
    serve.add_argument("--port", type=int, default=8765)
    watch = commands.add_parser("watch", help="Poll vault and update local index")
    watch.add_argument("--interval", type=float, default=5)
    model = commands.add_parser("model-download", help="Explicitly download local E5 weights")
    model.add_argument(
        "--destination", type=Path, default=Path(".memory-bridge/models/multilingual-e5-small")
    )
    return root


def run(args: argparse.Namespace) -> int:
    if args.command == "init":
        result = initialize_vault(args.path, git=args.git, language=args.language)
        config = args.config or Path("memory-bridge.toml")
        try:
            with config.open("x", encoding="utf-8") as stream:
                stream.write(f"vault = {json.dumps(result['vault'], ensure_ascii=False)}\n")
                stream.write(f'language = "{args.language}"\n')
                stream.write('embeddings = "none"\n')
            result["config_created"] = str(config.resolve())
        except FileExistsError:
            result["config_preserved"] = str(config.resolve())
        emit(result)
        return 0
    if args.command == "restore":
        emit(Backups.restore(args.archive, args.destination))
        return 0
    if args.command == "model-download":
        from .embeddings import download_model

        destination = args.destination.expanduser().resolve()
        revision = download_model(str(destination))
        emit({"path": str(destination), "revision": revision})
        return 0
    settings = load_settings(args.config, args.vault)
    if args.command == "mcp":
        from .mcp_server import create_mcp

        create_mcp(
            settings, read_only=args.read_only, allow_project_writes=args.allow_project_writes
        ).run(transport="stdio")
        return 0
    if args.command == "serve":
        import uvicorn

        from .api import create_app

        token = os.environ.get("MEMORY_BRIDGE_API_TOKEN", "")
        app = create_app(settings, token)
        uvicorn.run(app, host="127.0.0.1", port=args.port, log_level="warning", access_log=False)
        return 0
    index = MemoryIndex(settings)
    if args.command == "personal":
        from .personal.service import Personal

        params = json.loads(sys.stdin.read() if args.json == "-" else args.json)
        if not isinstance(params, dict):
            raise ValueError("JSON object required")
        app = Personal(index)
        if args.action == "forma":
            from .personal.forma import analyze

            emit(
                analyze(
                    json.loads(Path(params["file"]).expanduser().read_text()), settings.language
                )
            )
        elif args.action == "record":
            if not args.apply:
                raise ValueError("Explicit --apply required")
            emit(git_bindings.prompt(settings, app.record(**params)))
        else:
            emit(app.query(args.action, **params))
        return 0
    if args.command == "index":
        report = index.sync(embed=args.embed)
        emit(report)
        return 0 if not report.warnings else 1
    if args.command == "search":
        filters = SearchFilters(
            tags=args.tag,
            category=args.category,
            project=args.project,
            source=args.source,
            updated_after=args.updated_after,
            updated_before=args.updated_before,
            include_archived=args.include_archived,
        )
        emit(index.search(args.query, args.limit, filters))
    elif args.command == "get":
        emit(index.get(args.note_id))
    elif args.command == "context":
        result = index.context(args.topic, args.token_budget)
        if args.write_ai_context:
            from .context_export import write_ai_context

            emit(write_ai_context(index, result.markdown))
        else:
            print(result.markdown, end="")
            if result.warnings:
                print("Warnings: " + "; ".join(result.warnings), file=sys.stderr)
    elif args.command == "recent":
        emit(index.recent(args.limit))
    elif args.command == "projects":
        emit(index.projects())
    elif args.command == "project":
        projects = Projects(index)
        if args.project_command == "list":
            emit(projects.list())
        elif args.project_command == "context":
            emit(
                projects.context(
                    args.project,
                    args.token_budget,
                    compact=args.compact,
                    topic=args.topic,
                    cross_project=args.cross_project,
                )
            )
        elif args.project_command == "git-decision":
            emit(git_bindings.decide(settings, args.offer_id, args.enable))
        elif args.project_command == "git-forget":
            emit(git_bindings.forget(settings, args.project))
        elif args.project_command in ("save", "register"):
            if args.project_command == "register":
                checkpoint = ProjectCheckpoint(
                    project=args.project,
                    kind="registration",
                    summary="Проект зарегистрирован."
                    if settings.language == "ru"
                    else "Project registered.",
                    source="memory:project-register",
                    artifacts=[str(args.workspace.expanduser().absolute())]
                    if args.workspace
                    else [],
                )
            else:
                checkpoint = ProjectCheckpoint.model_validate_json(
                    args.file.read_text(encoding="utf-8")
                )
            emit(git_bindings.prompt(settings, projects.save(checkpoint, apply=args.apply)))
    elif args.command == "backup":
        with Proposals(index).lock:
            emit({"backup": str(Backups(settings).create())})
    elif args.command == "doctor":
        report = doctor(index)
        emit(report)
        return 0 if report["ok"] else 1
    elif args.command == "watch":
        if args.interval < 1:
            raise ValueError("interval must be at least 1 second")
        while True:
            emit(index.sync())
            time.sleep(args.interval)
    else:
        state = Proposals(index)
        if args.command == "propose":
            emit(state.propose(args.text, args.source, args.title, args.tag))
        elif args.command == "update":
            emit(state.update(args.note_id, Changes.model_validate_json(args.changes), args.source))
        elif args.command == "proposals":
            emit(state.list(args.status))
        elif args.command == "preview":
            preview = state.preview(args.proposal_id)
            print(preview["diff"])
            emit({"review": preview["proposal"]["payload"]})
        elif args.command == "approve":
            if not args.yes:
                raise ValueError("Review memory preview ID, then confirm: memory approve ID --yes")
            emit(git_bindings.prompt(settings, state.approve(args.proposal_id)))
        elif args.command == "reject":
            emit(state.reject(args.proposal_id))
        elif args.command == "history":
            emit(state.history(args.proposal_id))
        elif args.command == "conflicts":
            emit(state.conflicts())
    return 0


def main() -> None:
    try:
        code = run(parser().parse_args())
    except KeyboardInterrupt:
        code = 130
    except ImportError:
        print("memory: Install semantic dependencies: uv sync --extra semantic", file=sys.stderr)
        code = 1
    except (ValueError, OSError, sqlite3.Error, RuntimeError, zipfile.BadZipFile) as exc:
        print(f"memory: {exc}", file=sys.stderr)
        code = 1
    raise SystemExit(code)


if __name__ == "__main__":
    main()
