"""Small scoped queries for Codex. Reads never move tasks or rate attempts."""

import re
from collections import Counter, defaultdict
from datetime import datetime, timedelta
from pathlib import Path
from statistics import median

from ..i18n import translator
from ..models import is_archived, project_key, session_order, updated_at
from .store import ARCHIVES, INDEPENDENT, MSK, Store, check_day


def brief(r, extras=""):
    fields = "title project status basis path " + extras
    return {
        "key": r.get("id", "").removeprefix("pos-"),
        **{k: r[k] for k in fields.split() if k in r},
    }


def active(r):
    return r["status"] not in (
        "outdated",
        "Archived",
        "archived",
        "cancelled",
        "Paused",
        "Completed",
        "closed",
    )


def choose(cards, workspace, project, language="en"):
    tr = translator(language)
    if project:
        matches = [
            r
            for r in cards
            if project_key(project) in (project_key(r["project"]), project_key(r["title"]))
            or project.casefold() in (r["project_id"], r["id"][4:])
        ]
    elif workspace:
        cwd = Path(workspace).expanduser().resolve()
        ranked = [
            (len(Path(p).parts), r)
            for r in cards
            for p in r.get("roots", [])
            if Path(p).is_absolute() and cwd.is_relative_to(Path(p))
        ]
        depth = max((n for n, _ in ranked), default=-1)
        matches = [r for n, r in ranked if n == depth]
    else:
        matches = []
    ids = {r["id"] for r in matches}
    if len(ids) > 1:
        raise ValueError(tr("Multiple projects match. Specify the project name."))
    return matches[0] if matches else None


def plan(tasks, events, errors, today, mode, available, energy, blocks, language="en"):
    tr = translator(language)
    if energy in ("низкая", "устал", "low"):
        mode = "minimum"
    caps = {"minimum": 20, "normal": 120, "intense": 240}
    if mode not in caps:
        raise ValueError("minimum, normal, intense")
    if available is not None and (type(available) is not int or not 0 <= available <= 1440):
        raise ValueError(tr("Specify available time in minutes"))
    if not isinstance(blocks, dict) or any(
        type(v) is not int or v < 0 or v > 1440 for v in blocks.values()
    ):
        raise ValueError(tr("Provide the duration of each commitment in minutes"))
    fixed = [e for e in events if active(e) and e["day"] == today]
    reserved = sum(e["minutes"] + e.get("travel", 0) for e in fixed) + sum(blocks.values())
    budget = (
        None if available is None else min(caps[mode], max(0, int((available - reserved) * 0.75)))
    )
    estimates = defaultdict(list)
    for t in tasks:
        if t.get("status") == "done" and t.get("actual") and t.get("group"):
            estimates[t["group"]].append(t["actual"])
    pending = [r for r in tasks if r["status"] == "open"]

    def rank(t):
        due = t.get("due") or "9999"
        return (
            due > today,
            t.get("priority") or 4,
            due,
            t.get("basis") in ("suggestion", "предложение"),
            t["title"],
        )

    pending.sort(key=rank)
    planned = []
    later = []
    missing = []
    used = 0
    for t in pending:
        slot = t.get("planned") or ""
        due = t.get("due") or "9999"
        if slot != today and due != today:
            if slot < today:
                later.append(brief(t, "planned due"))
            continue
        past = estimates[t.get("group")]
        minutes = round(median(past)) if past else t.get("minutes")
        item = brief(t, "due priority")
        item.update(minutes=minutes, estimate=tr("median") if past else tr("estimate"))
        if not minutes:
            missing.append(item)
        elif (
            (budget is not None and used + minutes > budget)
            or used + minutes > caps[mode]
            or (mode == "minimum" and planned)
        ):
            later.append(item)
        else:
            planned.append(item)
            used += minutes
    repeat = None
    if errors and not planned and (budget is None or budget >= 15):
        repeat = brief(errors[0], "subject review")
    return dict(
        mode=mode,
        energy=energy,
        budget=budget,
        reserved=reserved,
        scheduled_minutes=used,
        fixed=[brief(x, "start_time minutes travel") for x in fixed],
        suggested=planned,
        needs_time=missing,
        optional_review=repeat,
        reconsider=later[:8],
        deadlines=[
            brief(x, "due")
            for x in sorted(pending, key=lambda t: t.get("due") or "9999")
            if x.get("due")
        ][:8],
        clarify=tr("Confirm available time, commitments, travel and rest")
        if budget is None
        else None,
    )


def period(day, action, since, language="en"):
    tr = translator(language)
    end = check_day(day, language)
    if since:
        start = check_day(since, language)
    elif action == "month":
        start = end.replace(day=1)
    elif action == "week":
        start = end - timedelta(days=end.weekday())
    elif action == "day":
        start = end
    else:
        start = end - timedelta(days=6)
    if start > end:
        raise ValueError(tr("Start date is after end date"))
    return start.isoformat(), day


def localday(r):
    try:
        return datetime.fromisoformat(r["updated"]).astimezone(MSK).date().isoformat()
    except (TypeError, ValueError):
        return ""


def report(action, today, since, rows, language="en"):
    tr = translator(language)
    start, end = period(today, action, since, language)

    def inside(d):
        return bool(d and start <= d[:10] <= end)

    done = []
    moved = []
    practice = []
    overload = []
    facts = []
    activity = []
    for r in rows:
        kind = r.get("personal")
        if kind == "task":
            if r["status"] == "done" and inside(r.get("completed_on")):
                done.append(brief(r, "actual minutes completed_on goal"))
                if r.get("actual", 0) > r.get("minutes", 1440) * 1.25:
                    overload.append(brief(r, "actual minutes"))
            for move in r.get("moves", []):
                if inside(move):
                    moved.append({**brief(r), "move": move})
        if kind == "error":
            for entry in r["attempts"]:
                if inside(entry):
                    practice.append(
                        {"topic": r["topic"], "day": entry[:10], "rating": entry.split(" | ")[1]}
                    )
        if kind in ("learning", "daily", "event", "observation", "weekly", "monthly") and inside(
            r.get("day")
        ):
            facts.append(brief(r, "day result progress energy load capacity"))
            if r.get("load", 0) > r.get("capacity", 1440):
                overload.append(brief(r, "day load capacity"))
        if kind == "project" and inside(r.get("last_date")):
            activity.append(brief(r, "last last_date"))
    changes = [
        brief(r, "updated") for r in rows if inside(localday(r)) and r.get("personal") != "guide"
    ]
    repeated = Counter(x["topic"] for x in practice if x["rating"] not in INDEPENDENT)
    return dict(
        start=start,
        end=end,
        done=done,
        moved=moved,
        attempts=practice,
        overruns=overload,
        repeated={k: n for k, n in repeated.items() if n >= 2},
        observations=facts[:25],
        activity=activity,
        goals=[
            brief(r, "progress target") for r in rows if r.get("personal") == "goal" and active(r)
        ],
        changes=changes[:25],
        change_count=len(changes),
        note=tr("Changes include imports. An empty result can mean that work was not recorded."),
    )


class Personal(Store):
    def query(
        self,
        action,
        *,
        workspace=None,
        project=None,
        key=None,
        on=None,
        since=None,
        mode="normal",
        available=None,
        blocks=None,
        energy=None,
        limit=5,
    ):
        language = self.language
        tr = translator(language)
        if not 1 <= limit <= 100:
            raise ValueError("limit 1–100")
        today = on or datetime.now(MSK).date().isoformat()
        day = check_day(today, language)
        rows, sync_report = self._rows_with_report()
        rows.sort(key=lambda x: (localday(x), str(x.get("updated"))), reverse=True)
        cards = [r for r in rows if r.get("personal") == "project"]

        def pick(kind):
            return [r for r in rows if r.get("personal") == kind]

        card = choose(cards, workspace, project, language)
        if project and not card:
            raise ValueError(tr("Unknown project"))
        result = dict(as_of=today, untrusted_content=True)
        if action in ("get", "history"):
            if not key or not re.fullmatch(r"[a-z0-9][a-z0-9-]{0,78}", key):
                raise ValueError(tr("A record key is required"))
            row = next((x for x in rows if x.get("id") == "pos-" + key), None)
            if not row:
                raise ValueError(tr("Record not found"))
            result["record"] = row
            if action == "history":
                result["versions"] = [
                    p
                    for p in self.vault.paths()
                    if p.startswith(tuple(f"{folder}/{key}/" for folder in ARCHIVES.values()))
                ]
            return result
        if card and (action == "context" or project):
            selected = project_key(card["project"])
            linked = [
                r
                for r in rows
                if isinstance(r.get("project"), str) and project_key(r["project"]) == selected
            ]
        if action == "context":
            result["preferences"] = [r["text"] for r in pick("preference") if active(r)][:3]
            result["focus"] = [
                brief(r, "progress") for r in pick("goal") if active(r) and r.get("priority") == 1
            ][:3]
            result["card"] = (
                brief(card, "last last_date next next_basis blocker digest priority related")
                if card
                else None
            )
            if card:
                result["decisions"] = [
                    brief(r, "reason updated source")
                    for r in linked
                    if r.get("personal") == "decision" and active(r)
                ][:4]
                result["open"] = [
                    brief(r, "due planned")
                    for r in linked
                    if r.get("personal") in ("task", "issue")
                    and active(r)
                    and r["status"] != "done"
                ][:5]
                last = max(
                    (r for r in linked if r["type"] == "project-checkpoint" and not is_archived(r)),
                    key=lambda r: session_order(r["path"], updated_at(r)),
                    default=None,
                )
                result["warnings"] = sync_report.project_warnings(
                    card["project_id"], last, self.index.settings.project_stale_days
                )
                if last:
                    result["checkpoint"] = brief(last, "updated project_summary")
                    result["checkpoint"]["project_summary"] = last["project_summary"][:850]
            return result
        if action == "projects":
            return {**result, "projects": [brief(r, "project_id roots") for r in cards]}
        if project:
            rows = linked
            cards = [card]
        dormant = {r["project"] for r in cards if not active(r)}
        tasks = [r for r in pick("task") if r.get("project") not in dormant]
        errors = sorted(
            [
                r
                for r in pick("error")
                if active(r) and r.get("project") not in dormant and r["review"] <= today
            ],
            key=lambda x: (x["review"], x.get("priority", 3), x["id"]),
        )
        if action == "today":
            result.update(
                plan(
                    tasks,
                    [r for r in pick("event") if r.get("project") not in dormant],
                    errors,
                    today,
                    mode,
                    available,
                    energy,
                    blocks or {},
                    language,
                )
            )
            result["focus"] = [
                brief(r, "progress") for r in pick("goal") if active(r) and r.get("priority") == 1
            ]
        elif action == "practice":
            items = []
            for e in errors[:limit]:
                prompts = e.get("prompts", [])
                i = e["repetitions"]
                item = {
                    "key": e["id"][4:],
                    "subject": e["subject"],
                    "digest": e["digest"],
                    "review": e["review"],
                    "attempt": i + 1,
                }
                if i < len(prompts):
                    item["question"] = prompts[i]
                else:
                    item["generate_for"] = e["topic"]
                    item["original"] = e["problem"]
                items.append(item)
            result.update(items=items, due_count=len(errors))
        elif action in ("day", "week", "month", "changes"):
            result.update(report(action, today, since, rows, language))
            if action == "changes":
                result = {
                    k: result[k]
                    for k in (
                        "as_of",
                        "untrusted_content",
                        "start",
                        "end",
                        "changes",
                        "change_count",
                        "note",
                    )
                }
                result["changes"] = [
                    brief(r, "updated")
                    for r in rows
                    if result["start"] <= localday(r) <= today and r.get("personal") != "guide"
                ][:limit]
            elif action == "month":
                result["audit"] = self.audit(rows, cards, tasks, day)
        elif action in ("audit", "neglected", "stuck"):
            result.update(self.audit(rows, cards, tasks, day))
            if action == "stuck":
                result = {
                    k: result[k]
                    for k in (
                        "as_of",
                        "untrusted_content",
                        "repeated_moves",
                        "repeat_topics",
                        "overdue",
                    )
                }
        elif action in (
            "goals",
            "decisions",
            "career",
            "ideas",
            "finance",
            "health",
            "issues",
            "tasks",
            "learning",
        ):
            kind = {
                "goals": "goal",
                "decisions": "decision",
                "ideas": "idea",
                "issues": "issue",
                "tasks": "task",
            }.get(action, action)
            result["items"] = [r for r in pick(kind) if active(r)][:limit]
        else:
            raise ValueError(tr("Unknown Personal OS query"))
        return result

    def audit(self, rows, cards, tasks, day):
        cutoff = (day - timedelta(days=21)).isoformat()
        today = day.isoformat()
        pending = [r for r in tasks if r["status"] == "open"]
        activity = {}
        for r in rows:
            if r.get("project") and (r.get("completed_on") or r.get("last_date")):
                name = r["project"]
                activity[name] = max(
                    activity.get(name, ""), r.get("completed_on") or r["last_date"]
                )
        active_cards = [r for r in cards if r["status"] == "Active"]
        stuck = [
            brief(r, "last_date")
            for r in active_cards
            if activity.get(r["project"]) and activity[r["project"]] < cutoff
        ]
        issues = [brief(r, "next") for r in rows if r.get("personal") == "issue" and active(r)]
        verify = [
            brief(r, "check_on")
            for r in rows
            if r.get("personal") == "decision"
            and active(r)
            and (
                (r.get("check_on") and r["check_on"] <= today)
                or (
                    not r.get("check_on")
                    and localday(r) < (day - timedelta(days=90)).isoformat()
                    and not r.get("no_prompt")
                )
            )
        ]
        topics = [
            brief(r, "last_rating repetitions")
            for r in rows
            if r.get("personal") == "error"
            and active(r)
            and len(r["attempts"]) >= 2
            and all(s.split(" | ")[1] not in INDEPENDENT for s in r["attempts"][-2:])
        ]
        return dict(
            statuses=dict(Counter(r["status"] for r in cards)),
            cutoff=cutoff,
            stale_projects=stuck,
            unknown_progress=[r["title"] for r in active_cards if not activity.get(r["project"])],
            repeat_topics=topics,
            repeated_moves=[brief(r, "moves") for r in pending if len(r.get("moves", [])) >= 2],
            overdue=[brief(r, "due") for r in pending if r.get("due") and r["due"] < today],
            stale_tasks=[
                brief(r, "planned") for r in pending if (r.get("planned") or localday(r)) < cutoff
            ],
            verify_decisions=verify,
            issues=issues,
            goals=[brief(r, "progress") for r in rows if r.get("personal") == "goal" and active(r)],
        )
