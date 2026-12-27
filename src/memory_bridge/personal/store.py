"""One authoritative Markdown note per key. A revision preserves the prior bytes."""

from __future__ import annotations

import hashlib
import json
import re
from datetime import date, datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

import yaml

from ..i18n import translator
from ..projects import project_identity
from ..proposals import Proposals
from ..vault import VaultError

MSK = ZoneInfo("Europe/Moscow")
FOLDERS = dict(
    project="02_Projects",
    goal="08_Goals",
    preference="01_Profile",
    profile="01_Profile",
    decision="04_Decisions",
    task="00_Inbox/Tasks",
    event="09_Daily",
    daily="09_Daily",
    weekly="10_Weekly",
    monthly="15_Reviews",
    error="03_Learning/Errors",
    learning="03_Learning",
    career="11_Career",
    finance="12_Finance",
    health="13_Health",
    idea="14_Ideas",
    observation="09_Daily",
    issue="00_Inbox",
    guide="99_System/Personal",
)
RUSSIAN_FOLDERS = {"task": "00_Inbox/Задачи", "error": "03_Learning/Ошибки"}
ARCHIVES = {"en": "07_Archive/Versions", "ru": "07_Archive/Версии"}
INDEPENDENT = {"independent", "сам"}


def folder_for(kind, language):
    if language == "ru":
        return RUSSIAN_FOLDERS.get(kind, FOLDERS[kind])
    return FOLDERS[kind]


STATUS = {"Active", "Maintenance", "Paused", "Completed", "Archived", "Idea", "Unknown"}
CAUSES = {
    "knowledge gap",
    "forgotten material",
    "misunderstanding",
    "inattention",
    "arithmetic error",
    "implementation error",
    "time limit",
    "unknown",
    "Пробел в знаниях",
    "Забытый материал",
    "Непонимание условия",
    "Невнимательность",
    "Арифметическая ошибка",
    "Ошибка реализации",
    "Нехватка времени",
    "Не установлено",
}
RATINGS = {"independent", "hint", "answer", "unsolved", "сам", "подсказка", "ответ", "не решил"}
DAYS = (1, 3, 7, 14, 30)
SECRET = re.compile(
    r"(?i)(?:-----BEGIN [\w ]*PRIVATE KEY|\b(?:sk-[\w-]{14,}|gh[pousr]_[\w-]{16,}|"
    r"github_pat_[\w-]{14,}|AKIA[A-Z\d]{16}|xox[baprs]-[\w-]{8,}|\d{7,}:\w[\w-]{25,})|"
    r"\b(?:password|passwd|secret|пароль|токен|token|api[ _-]?key|authorization|access_token)"
    r"\s*[\"']?\s*[:=]\s*\S|bearer\s+\S+|://[^\s/]+:[^\s/]+@|!\[.*?\]\(https?://|<img\b)"
)


def safe_content(data, language="en"):
    tr = translator(language)
    raw = json.dumps(data, ensure_ascii=False, allow_nan=False)
    if SECRET.search(raw) or "<!-- /personal-os -->" in raw:
        raise ValueError(tr("Possible secret or external attachment. Write rejected."))


def check_day(value, language="en"):
    tr = translator(language)
    if not isinstance(value, str) or not re.fullmatch(r"\d{4}-\d\d-\d\d", value):
        raise ValueError(tr("Use YYYY-MM-DD for dates"))
    return date.fromisoformat(value)


def valid_fields(kind, fields, language="en"):
    tr = translator(language)
    if not isinstance(fields, dict) or not fields:
        raise ValueError(tr("Record fields are required"))
    if kind not in FOLDERS or kind == "guide":
        raise ValueError(tr("Unknown record type"))
    for key, value in fields.items():
        if not re.fullmatch(r"[a-z][a-z0-9_]{0,39}", key) or key in {
            "id",
            "type",
            "created",
            "updated",
            "source",
            "sensitivity",
            "memory_bridge",
            "private",
            "personal",
            "project_id",
            "aliases",
            "tags",
            "cssclasses",
            "version",
            "moves",
            "attempts",
            "stage",
            "repetitions",
            "completed_on",
            "file",
            "last_rating",
            "closed_on",
            "digest",
            "path",
            "history",
            "key",
            "kind",
            "events",
            "revisions",
            "hash",
            "template",
            "position",
            "publish",
        }:
            raise ValueError(tr("Reserved field {key}").format(key=key))
        if key in {"roots", "docs", "prompts"} and not isinstance(value, list):
            raise ValueError(tr("Expected a list"))
        if isinstance(value, list):
            if not all(isinstance(s, str) and len(s) <= 2000 for s in value):
                raise ValueError(tr("Expected a list of strings"))
        elif not isinstance(value, (str, int, float, bool)) or len(str(value)) > 7500:
            raise ValueError(tr("Invalid field value"))
        if (
            key
            in ("day", "due", "planned", "review", "last_date", "until", "start", "end", "check_on")
            and value
        ):
            check_day(value, language)
        if key in ("minutes", "actual", "priority", "travel", "capacity", "load"):
            if type(value) is not int or not 0 <= value <= (5 if key == "priority" else 1440):
                raise ValueError(key)
        if key in (
            "title",
            "project",
            "area",
            "status",
            "basis",
            "reason",
            "subject",
            "topic",
            "group",
            "goal",
            "text",
            "origin",
            "result",
            "rating",
            "attempt_id",
            "question",
            "problem",
            "next",
            "last",
            "cause",
            "energy",
            "start_time",
            "answer",
            "progress",
            "evidence",
            "wrong",
            "correct",
            "blocker",
            "category",
        ) and not isinstance(value, str):
            raise ValueError(tr("Expected a string for {key}").format(key=key))
    if "confidence" in fields and (
        type(fields["confidence"]) not in (int, float) or not 0 <= fields["confidence"] <= 1
    ):
        raise ValueError("confidence")
    if (
        "repo" in fields
        and fields["repo"]
        and not re.fullmatch(r"https://[a-zA-Z0-9._/-]+", fields["repo"])
    ):
        raise ValueError(tr("Use a plain HTTPS repository URL"))
    if "roots" in fields and (
        not isinstance(fields["roots"], list)
        or not all(Path(x).is_absolute() for x in fields["roots"])
    ):
        raise ValueError(tr("Use absolute paths"))


def validate(m, language="en"):
    tr = translator(language)
    if not m.get("title", "").strip() or len(m["title"]) > 180 or "\n" in m["title"]:
        raise ValueError(tr("Provide a short title"))
    if not (m.get("project") or m.get("area")):
        raise ValueError(tr("A project or area is required"))
    if m["basis"] not in (
        "fact",
        "reported",
        "hypothesis",
        "suggestion",
        "decision",
        "archive",
        "факт",
        "со слов",
        "гипотеза",
        "предложение",
        "решение",
        "архив",
    ):
        raise ValueError(tr("Specify the basis for this record"))
    kind = m["personal"]
    if kind == "project" and (m["status"] not in STATUS or not m.get("project")):
        raise ValueError(tr("Check the project name and status"))
    if kind == "decision" and (m["basis"] not in ("decision", "решение") or not m.get("reason")):
        raise ValueError(
            tr("Provide a confirmed decision and its reason, or state that the reason is unknown")
        )
    if kind == "error" and m.get("cause") not in CAUSES:
        raise ValueError(tr("Specify an error category"))
    if kind == "career" and m.get("origin", "unknown") not in (
        "independent",
        "AI-assisted",
        "example",
        "unknown",
        "сам",
        "с ИИ",
        "пример",
        "неизвестно",
    ):
        raise ValueError(tr("Specify the origin of the work"))
    required = {
        "error": "subject topic problem wrong cause correct review",
        "idea": "problem audience alternatives payment demand cost complexity risks validation",
        "task": "status",
        "event": "day minutes",
        "finance": "category day",
        "goal": "progress",
        "daily": "day",
        "weekly": "day",
        "monthly": "day",
    }
    for field in required.get(kind, "").split():
        if m.get(field) in ("", None):
            raise ValueError(tr("Required field: ") + field)
    if kind == "finance" and m["category"] in ("income", "expense", "доход", "расход"):
        if (
            not m.get("currency")
            or type(m.get("amount")) not in (int, float)
            or not m["amount"] > 0
        ):
            raise ValueError(tr("Enter the actual amount and currency"))
    if kind == "task" and m["status"] not in {"open", "done", "deferred", "cancelled", "outdated"}:
        raise ValueError(tr("Invalid task status"))
    if m.get("start_time"):
        datetime.strptime(m["start_time"], "%H:%M")


def transition(m, fields, today, language="en"):
    tr = translator(language)
    kind = m["personal"]
    data = fields.copy()
    if kind == "task":
        if m.get("planned") and "planned" in data and m["planned"] != data["planned"]:
            m.setdefault("moves", []).append(
                f"{today} | {m['planned']} → {data['planned'] or tr('unscheduled')}"
            )
        if data.get("status") == "done" and m.get("status") != "done":
            m["completed_on"] = data.get("day") or today
        if data.get("status") == "open":
            m.pop("completed_on", None)
    if kind == "error":
        m.setdefault("repetitions", 0)
        m.setdefault("stage", 0)
        m.setdefault("attempts", [])
        if "rating" in data:
            rating = data.pop("rating")
            aid = data.pop("attempt_id", "")
            if rating not in RATINGS or not re.fullmatch(r"[\w-]{1,80}", aid):
                raise ValueError(tr("Provide a rating and a unique attempt_id"))
            day = data.pop("day", today)
            if day > today or (m["attempts"] and m["attempts"][-1][:10] > day):
                raise ValueError(tr("Check the attempt date"))
            entry = f"{day} | {rating} | {aid}"
            if any(row.endswith(" | " + aid) for row in m["attempts"]):
                if entry in m["attempts"]:
                    return False
                raise ValueError(tr("This attempt ID is already in use"))
            same = any(
                row.startswith(day + " | " + value + " |")
                for row in m["attempts"]
                for value in INDEPENDENT
            )
            stage = min(len(DAYS), m["stage"] + int(not same)) if rating in INDEPENDENT else 0
            m["attempts"].append(entry)
            m.update(repetitions=len(m["attempts"]), stage=stage, last_rating=rating)
            data["review"] = (
                check_day(day, language) + timedelta(days=DAYS[max(0, stage - 1)])
            ).isoformat()
    m.update(data)
    return True


def pack(meta, body, language="en"):
    tr = translator(language)
    header = yaml.safe_dump(meta, sort_keys=False, allow_unicode=True, width=2000)
    if len(header.encode()) > 60000:
        raise ValueError(tr("Too many properties"))
    return "---\n" + header + "---\n" + body


class Store:
    def __init__(self, index):
        self.index = index
        self.language = index.settings.language
        self.vault = index.vault
        self.lock = Proposals(index).lock

    def rows(self):
        rows, _ = self._rows_with_report()
        return rows

    def _rows_with_report(self):
        report = self.index.sync()
        with self.index.connect() as db:
            rows = db.execute(
                "SELECT metadata,path,digest FROM notes WHERE "
                "json_extract(metadata,'$.personal') IS NOT NULL OR "
                "json_extract(metadata,'$.type')='project-checkpoint'"
            ).fetchall()
        result = []
        for r in rows:
            m = json.loads(r["metadata"])
            if m.get("type") == "project-checkpoint" and m.get("project") and m.get("updated"):
                result.append({**m, "path": r["path"], "digest": r["digest"]})
                continue
            if (
                isinstance(m.get("personal"), str)
                and m["personal"] in FOLDERS
                and str(m.get("id", "")).startswith("pos-")
                and m.get("updated")
                and m.get("title")
                and m.get("status")
            ):
                result.append({**m, "path": r["path"], "digest": r["digest"]})
        return result, report

    def record(self, kind, key, fields, source, expected=None, *, batch=False):
        language = self.language
        tr = translator(language)
        if (
            not isinstance(source, str)
            or not source.strip()
            or len(source) > 500
            or not re.fullmatch(r"[a-z0-9][a-z0-9-]{0,78}", key)
        ):
            raise ValueError(tr("Provide a stable key and source"))
        safe_content([key, source, fields], language)
        valid_fields(kind, fields, language)
        with self.lock:
            now = datetime.now(MSK)
            stamp = now.isoformat()
            today = stamp[:10]
            uid = "pos-" + key
            if not batch:
                self.index.sync()
            with self.index.connect() as db:
                paths = [
                    r["path"] for r in db.execute("SELECT path FROM notes WHERE note_id=?", (uid,))
                ]
            if len(paths) > 1:
                raise VaultError(tr("Duplicate record IDs"))
            old = self.vault.read(paths[0]) if paths else None
            if old and (
                old.metadata.get("personal") != kind
                or not old.path.startswith(
                    tuple(folder_for(kind, lang) + "/" for lang in ("en", "ru"))
                )
            ):
                raise VaultError(tr("This key is in use"))
            if old and batch:
                return dict(status="exists", path=old.path)
            meta = (
                old.metadata.copy()
                if old
                else dict(
                    id=uid,
                    personal=kind,
                    type="personal-" + kind,
                    created=stamp,
                    status={"task": "open", "project": "Unknown"}.get(kind, "active"),
                    basis=tr("reported"),
                    confidence=0.8,
                    sensitivity="personal",
                    tags=["personal-os", kind],
                )
            )
            if (
                old
                and kind == "project"
                and fields.get("project", meta["project"]) != meta["project"]
            ):
                raise ValueError(tr("Changing project identity requires a separate migration"))
            if (
                old
                and meta.get("basis")
                in ("decision", "fact", "reported", "решение", "факт", "со слов")
                and fields.get("basis") in ("hypothesis", "suggestion", "гипотеза", "предложение")
            ):
                raise ValueError(tr("Save the hypothesis separately"))
            before = json.dumps(meta, sort_keys=True, ensure_ascii=False)
            changed = transition(meta, fields, today, language)
            if old and (
                not changed or before == json.dumps(meta, sort_keys=True, ensure_ascii=False)
            ):
                return dict(
                    status="saved", duplicate=True, path=old.path, digest=old.digest, key=key
                )
            if (old.digest if old else None) != expected:
                raise VaultError(
                    tr("Record changed or already exists. Fetch the latest digest with get")
                )
            meta.update(updated=stamp, source=source)
            validate(meta, language)
            if kind == "project":
                meta["project_id"] = project_identity(meta["project"])
                meta["project_summary"] = meta.get("last", meta.get("purpose", ""))
                if not batch and not old:
                    with self.index.connect() as db:
                        other = db.execute(
                            "SELECT 1 FROM notes WHERE json_extract(metadata,'$.personal')="
                            "'project' AND json_extract(metadata,'$.project_id')=?",
                            (meta["project_id"],),
                        ).fetchone()
                    if other:
                        raise ValueError(tr("A card already exists for this project"))
            if not batch and meta.get("project") and kind != "project":
                with self.index.connect() as db:
                    match = db.execute(
                        "SELECT 1 FROM notes WHERE json_extract(metadata,'$.personal')="
                        "'project' AND json_extract(metadata,'$.project')=?",
                        (meta["project"],),
                    ).fetchone()
                if not match:
                    raise ValueError(tr("Use the exact project name from its card"))
            folder = folder_for(kind, language) + (
                "/" + meta["project_id"] if kind == "project" else ""
            )
            slug = re.sub(r"[^\w .А-Яа-яЁё+–№·—-]", " ", meta["title"]).strip(" .")[:70]
            slug = " ".join(slug.split()) or kind
            prefix = meta.get("planned") or meta.get("day")
            if prefix and kind in (
                "task",
                "event",
                "daily",
                "weekly",
                "monthly",
                "observation",
                "finance",
            ):
                slug = prefix + " · " + slug
            path = old.path if old else f"{folder}/{slug}.md"
            if not old and (self.vault.root / path).exists():
                if not batch:
                    try:
                        occupied = self.vault.read(path)
                    except VaultError:
                        raise VaultError(tr("Path unavailable")) from None
                    if occupied.note_id == uid:
                        raise VaultError(tr("Refresh the index first"))
                path = f"{folder}/{slug[:50]} · {key}.md"
            from .views import render

            body = render(meta, language)
            if old:
                marker = "<!-- /personal-os -->"
                if marker not in old.text:
                    raise VaultError(tr("Note boundary missing. Inspect the file before editing"))
                body = body.split(marker)[0] + marker + old.text.split(marker, 1)[1]
            content = pack(meta, body, language)
            if len(content.encode()) > self.index.settings.max_note_bytes:
                raise VaultError(tr("Note too long"))
            self.vault.ensure_parent(path)
            if old:
                prev = f"{ARCHIVES[language]}/{key}/{old.digest}.md"
                self.vault.ensure_parent(prev)
                raw = self.vault._read(old.path)
                if hashlib.sha256(raw).hexdigest() != expected:
                    raise VaultError(tr("File changed"))
                saved = pack(
                    dict(
                        memory_bridge="exclude",
                        status="outdated",
                        previous_id=uid,
                        replaced=stamp,
                        digest=old.digest,
                    ),
                    raw.decode("utf-8"),
                    language,
                )
                try:
                    prior = self.vault._read(prev)
                except FileNotFoundError:
                    self.vault.write_atomic(prev, saved)
                else:
                    if not prior.endswith(raw):
                        raise VaultError(tr("Archive conflict"))
            self.vault.write_atomic(path, content, expected)
            if not batch:
                self.index.sync()
            return dict(
                status="saved",
                path=path,
                key=key,
                digest=self.vault.read(path).digest,
                duplicate=False,
            )
