"""Markdown views for Personal OS and Obsidian Bases."""

import json
from functools import partial
from pathlib import Path

import yaml

from ..i18n import translator

LABELS = dict(
    title="Entry",
    status="Status",
    priority="Priority",
    area="Area",
    project="Project",
    last="Last action",
    last_date="When",
    next="Next step",
    updated="Updated",
    minutes="Minutes",
    planned="Planned",
    due="Due",
    basis="Basis",
    confidence="Confidence",
    progress="Progress",
    review="Review",
    repetitions="Attempts",
    last_rating="Result",
    reason="Reason",
    day="Date",
    topic="Topic",
    subject="Subject",
    category="Category",
    blocker="Blocker",
    check_on="Check on",
    origin="Origin",
    evidence="Evidence",
    actual="Actual",
    validation="Demand",
    goal="Goal",
    group="Group",
    start_time="Start",
    personal="Type",
    author="Author",
    amount="Amount",
    currency="Currency",
    project_summary="Summary",
    source="Source",
    stage="Stage",
    result="Result",
    action="Action",
    text="Entry",
)
LABELS.update({"file.name": "Open", "file.mtime": "Updated"})


def table_labels(data):
    def prop(key):
        return key if "." in key else "note." + key

    data["properties"] = {prop(k): v for k, v in data["properties"].items()}
    for view in data["views"]:
        view["order"] = [prop(k) for k in view["order"]]
        for rule in view.get("sort", []):
            rule["property"] = prop(rule["property"])
        if {
            "note.next",
            "note.progress",
            "note.reason",
            "note.project_summary",
            "note.evidence",
            "note.last",
            "note.due",
        } & set(view["order"]):
            view["rowHeight"] = "medium"
    return data


def base(name, test, cols, sort="updated", desc=True, limit=None, *, language="en"):
    tr = translator(language)
    columns = ["file.name", *cols.split()]
    view = dict(
        type="table",
        name=name,
        order=columns,
        sort=[dict(property=sort, direction="DESC" if desc else "ASC")],
    )
    if limit:
        view["limit"] = limit
    data = dict(
        filters={
            "and": [
                'file.ext == "md"',
                '!file.inFolder("07_Archive")',
                "private != true",
                'memory_bridge != "exclude"',
                test,
            ]
        },
        properties={k: dict(displayName=tr(LABELS.get(k, k))) for k in columns},
        views=[view],
    )
    return (
        "\n```base\n"
        + yaml.safe_dump(table_labels(data), sort_keys=False, allow_unicode=True, width=2000)
        + "```\n"
    )


def render(m, language="en"):
    tr = translator(language)
    table = partial(base, language=language)
    kind = m["personal"]
    lines = [
        "",
        "<!-- personal-os -->",
        "# " + m["title"],
        tr("[[Dashboard|Home]]  ·  ") + m["basis"] + "  ·  " + m["status"],
    ]
    if m.get("text"):
        lines.append(m["text"])
    if kind == "project":
        lines.append(m.get("purpose", ""))
        lines.append(
            tr("**Goal**  ")
            + m.get("goal", tr("unspecified"))
            + tr("  \n**Priority**  ")
            + str(m.get("priority") or tr("unset"))
        )
        lines.append(
            tr("> [!tip] Next step · ")
            + m.get("next_basis", tr("suggestion"))
            + "\n> "
            + m.get("next", tr("Undecided"))
        )
        for k, name in [
            ("done", tr("Completed")),
            ("verified", tr("Verified")),
            ("last", tr("Last significant action")),
            ("remaining", tr("Remaining work")),
            ("blocker", tr("Open question")),
            ("finish", tr("Completion criteria")),
        ]:
            lines.extend(["## " + name, m.get(k, tr("No information"))])
        lines.append(tr("## Resources"))
        lines.append(tr("**Technology**  ") + m.get("stack", tr("Not specified")))
        lines.extend(
            "- [" + tr("Source files") + f"]({Path(p).as_uri()}) · `{p}`"
            for p in m.get("roots", [])
        )
        if not m.get("roots"):
            lines.append(tr("No source directory specified."))
        if m.get("repo"):
            lines.append(tr("[Repository](") + m["repo"] + ")")
        for p in m.get("docs", []):
            lines.append(f"[{Path(p).name}]({Path(p).as_uri()})")
        if m.get("related"):
            lines.append(m["related"])
        project = json.dumps(m["project"], ensure_ascii=False)
        lines.append(tr("## Latest saved session"))
        lines.append(
            table(
                tr("History"),
                f'type == "project-checkpoint" && project == {project}',
                "updated project_summary",
                limit=1,
            )
        )
        lines.append(
            table(
                tr("Tasks and decisions"),
                f'(personal == "task" || personal == "decision") && project == {project} '
                '&& status != "outdated" && status != "done"',
                "status planned due",
                limit=10,
            )
        )
    else:
        for key, label in dict(
            project=tr("Project"),
            goal=tr("Goal"),
            progress=tr("Progress"),
            target=tr("Target"),
            reason=tr("Why"),
            day=tr("Date"),
            planned=tr("When"),
            due=tr("Due"),
            minutes=tr("Planned minutes"),
            actual=tr("Actual minutes"),
            travel=tr("Travel time in minutes"),
            energy=tr("Energy"),
            load=tr("Workload in minutes"),
            capacity=tr("Available minutes"),
            next=tr("Next step"),
            subject=tr("Subject"),
            topic=tr("Topic"),
            problem=tr("Question or problem"),
            wrong=tr("My attempt"),
            cause=tr("Cause"),
            explanation=tr("Explanation"),
            correct=tr("How to check"),
            review=tr("Next review"),
            repetitions=tr("Repetitions"),
            last_rating=tr("Last result"),
            result=tr("Result"),
            origin=tr("Origin"),
            evidence=tr("Evidence"),
            gap=tr("To verify"),
            interest=tr("Interest"),
            category=tr("Category"),
            amount=tr("Amount"),
            currency=tr("Currency"),
            audience=tr("Audience"),
            alternatives=tr("Alternatives"),
            payment=tr("Reason to pay"),
            demand=tr("How to check"),
            cost=tr("MVP cost"),
            complexity=tr("Complexity"),
            risks=tr("Risks"),
            validation=tr("Validation result"),
            recovery=tr("Recovery"),
        ).items():
            if key in m and m[key] != "":
                lines.append(f"**{label}**  {m[key]}")
        for key, label in [
            ("moves", tr("Rescheduled dates")),
            ("attempts", tr("Practice attempts")),
        ]:
            if m.get(key):
                lines.append("## " + label + "\n" + "\n".join("- " + x for x in m[key]))
    lines.extend(
        ["---", tr("**Source**  ") + m["source"], "<!-- /personal-os -->", tr("## My notes"), ""]
    )
    return "\n\n".join(lines)


def dashboard(language="en"):
    tr = translator(language)
    table = partial(base, language=language)
    sections = [
        tr("# Today"),
        tr(
            "[[99_System/Personal/Guide|Guide]] · [[99_System/Personal/Projects|All "
            "projects]] · [[99_System/Personal/Study|Mistakes]] · "
            "[[99_System/Personal/Decisions|Decisions]] · "
            "[[99_System/Personal/Reviews|Reviews]]"
        ),
        tr(
            "> [!tip] In Codex\n> “What’s on today?” uses your available time. “Let’s "
            "practice” gives you one question. “Review my day” records what you "
            "accomplished."
        ),
        tr("## Focus"),
        table(
            tr("Priorities"),
            'personal == "goal" && status == "active" && priority == 1',
            "progress",
        ),
        tr("## Today’s plan"),
        tr(
            "An empty list means nothing is scheduled today. Missed tasks remain under “To review”."
        ),
        table(
            tr("Today"),
            '(personal == "task" && status == "open" && planned && date(planned) == '
            "today()) || "
            '(personal == "event" && status == "active" && date(day) == today())',
            "start_time minutes basis",
            "start_time",
            False,
        ),
        tr("## Upcoming deadlines"),
        table(
            tr("Deadlines"),
            'personal == "task" && status == "open" && due',
            "due basis project",
            "due",
            False,
            6,
        ),
        tr("## In progress"),
        table(
            tr("Active"),
            'personal == "project" && status == "Active"',
            "priority next",
            "priority",
            False,
        ),
        tr("## Practice"),
        tr("Pick one topic. The review date is a reminder, not a deadline."),
        table(
            tr("Queue"),
            'personal == "error" && status == "active" && review && date(review) <= today()',
            "review last_rating",
            "review",
            False,
            4,
        ),
        tr("## To review"),
        table(
            tr("Unfinished"),
            'personal == "task" && (status == "deferred" || (status == "open" && '
            '(date(if(planned, planned, "2000-01-01")) < today())))',
            "planned due basis",
            "due",
            False,
            8,
        ),
        table(tr("Questions"), 'personal == "issue" && status == "active"', "basis next", limit=6),
        tr("## Decisions"),
        table(
            tr("Recent"), 'personal == "decision" && status == "active"', "reason updated", limit=4
        ),
        tr("## Paused"),
        table(tr("On hold"), 'personal == "project" && status == "Paused"', "last"),
        tr("## Goals"),
        table(
            tr("Areas"),
            'personal == "goal" && status == "active" && priority != 1',
            "progress",
            "priority",
            False,
        ),
        tr("## Changes"),
        table(
            tr("Recent entries"),
            '(personal && personal != "guide") || type == "project-checkpoint"',
            "file.mtime",
            "file.mtime",
            True,
            7,
        ),
        tr("## Sections"),
        tr(
            "[[99_System/Personal/Profile|Profile]] · [[99_System/Personal/Plan|All "
            "tasks]] · [[99_System/Personal/Career|Career]] · "
            "[[99_System/Personal/Finance|Finance]] · [[99_System/Personal/Ideas|Ideas]] · "
            "[[99_System/Personal/Journal|Journal and workouts]]"
        ),
    ]
    return "\n\n".join(sections) + "\n"
