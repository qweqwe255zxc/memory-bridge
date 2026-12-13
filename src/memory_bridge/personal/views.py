"""Markdown views. Obsidian Bases reads properties directly, including after midnight."""

import json
from pathlib import Path

import yaml

LABELS = dict(
    title="Запись",
    status="Состояние",
    priority="Приоритет",
    area="Область",
    project="Проект",
    last="Последнее действие",
    last_date="Когда",
    next="Следующий шаг",
    updated="Изменено",
    minutes="Мин",
    planned="План",
    due="Срок",
    basis="Основание",
    confidence="Достоверность",
    progress="Прогресс",
    review="Проверка",
    repetitions="Попытки",
    last_rating="Результат",
    reason="Причина",
    day="Дата",
    topic="Тема",
    subject="Предмет",
    category="Раздел",
    blocker="Что мешает",
    check_on="Сверить",
    origin="Происхождение",
    evidence="Подтверждение",
    actual="По факту",
    validation="Спрос",
    goal="Цель",
    group="Группа",
    start_time="Начало",
    personal="Тип",
    author="Автор",
    amount="Сумма",
    currency="Валюта",
    project_summary="Итог",
    source="Источник",
    stage="Этап",
    result="Результат",
    action="Действие",
    text="Запись",
)
LABELS.update({"file.name": "Открыть", "file.mtime": "Изменено"})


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


def base(name, test, cols, sort="updated", desc=True, limit=None):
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
        properties={k: dict(displayName=LABELS.get(k, k)) for k in columns},
        views=[view],
    )
    return (
        "\n```base\n"
        + yaml.safe_dump(table_labels(data), sort_keys=False, allow_unicode=True, width=2000)
        + "```\n"
    )


def render(m):
    kind = m["personal"]
    lines = [
        "",
        "<!-- personal-os -->",
        "# " + m["title"],
        "[[Dashboard|Главная]]  ·  " + m["basis"] + "  ·  " + m["status"],
    ]
    if m.get("text"):
        lines.append(m["text"])
    if kind == "project":
        lines.append(m.get("purpose", ""))
        lines.append(
            "**Цель**  "
            + m.get("goal", "не установлена")
            + "  \n**Приоритет**  "
            + str(m.get("priority") or "не задан")
        )
        lines.append(
            "> [!tip] Следующий шаг · "
            + m.get("next_basis", "предложение")
            + "\n> "
            + m.get("next", "Не определён")
        )
        for k, name in [
            ("done", "Что сделано"),
            ("verified", "Проверено"),
            ("last", "Последнее значимое действие"),
            ("remaining", "Осталось"),
            ("blocker", "Открытый вопрос"),
            ("finish", "Критерий завершения · ориентир"),
        ]:
            lines.extend(["## " + name, m.get(k, "Нет сведений")])
        lines.append("## Материалы")
        lines.append("**Технологии**  " + m.get("stack", "Не установлены"))
        lines.extend(f"- [Исходники]({Path(p).as_uri()}) · `{p}`" for p in m.get("roots", []))
        if not m.get("roots"):
            lines.append("Путь к исходникам не установлен.")
        if m.get("repo"):
            lines.append("[Репозиторий](" + m["repo"] + ")")
        for p in m.get("docs", []):
            lines.append(f"[{Path(p).name}]({Path(p).as_uri()})")
        if m.get("related"):
            lines.append(m["related"])
        project = json.dumps(m["project"], ensure_ascii=False)
        lines.append("## Последняя сохранённая сессия")
        lines.append(
            base(
                "История",
                f'type == "project-checkpoint" && project == {project}',
                "updated project_summary",
                limit=1,
            )
        )
        lines.append(
            base(
                "Задачи и решения",
                f'(personal == "task" || personal == "decision") && project == {project} '
                '&& status != "outdated" && status != "done"',
                "status planned due",
                limit=10,
            )
        )
    else:
        for key, label in dict(
            project="Проект",
            goal="Цель",
            progress="Прогресс",
            target="Ориентир",
            reason="Почему",
            day="Дата",
            planned="Когда",
            due="Срок",
            minutes="План, мин",
            actual="Факт, мин",
            travel="Дорога, мин",
            energy="Энергия",
            load="Нагрузка, мин",
            capacity="Доступно, мин",
            next="Следующий шаг",
            subject="Предмет",
            topic="Тема",
            problem="Условие или проблема",
            wrong="Моя попытка",
            cause="Категория причины",
            explanation="Пояснение",
            correct="Как проверить",
            review="Следующая проверка",
            repetitions="Повторений",
            last_rating="Последний результат",
            result="Результат",
            origin="Происхождение",
            evidence="Подтверждение",
            gap="Проверить",
            interest="Интерес",
            category="Раздел",
            amount="Сумма",
            currency="Валюта",
            audience="Аудитория",
            alternatives="Альтернативы",
            payment="Причина платить",
            demand="Как проверить",
            cost="Стоимость MVP",
            complexity="Сложность",
            risks="Риски",
            validation="Результат проверки",
            recovery="Восстановление",
        ).items():
            if key in m and m[key] != "":
                lines.append(f"**{label}**  {m[key]}")
        for key, label in [("moves", "Переносы"), ("attempts", "Самопроверки")]:
            if m.get(key):
                lines.append("## " + label + "\n" + "\n".join("- " + x for x in m[key]))
    lines.extend(
        ["---", "**Источник**  " + m["source"], "<!-- /personal-os -->", "## Мои заметки", ""]
    )
    return "\n\n".join(lines)


def dashboard():
    sections = [
        "# Сегодня",
        "[[99_System/Personal/Как пользоваться|Как пользоваться]] · "
        "[[99_System/Personal/Проекты|Все проекты]] · [[99_System/Personal/Учёба|Ошибки]] "
        "· [[99_System/Personal/Решения|Решения]] · [[99_System/Personal/Обзоры|Обзоры]]",
        "> [!tip] В Codex\n> «Что сегодня?» учитывает доступное время. «Давай повторение» даёт "
        "одно новое условие. «Итоги дня» сохраняет то, что получилось.",
        "## Главное",
        base("Приоритеты", 'personal == "goal" && status == "active" && priority == 1', "progress"),
        "## План на сегодня",
        "Пустой список означает, что на сегодня ничего не назначено. Пропущенные задачи остаются в "
        "разделе «Разобрать».",
        base(
            "На сегодня",
            '(personal == "task" && status == "open" && planned && date(planned) == today()) || '
            '(personal == "event" && status == "active" && date(day) == today())',
            "start_time minutes basis",
            "start_time",
            False,
        ),
        "## Ближайшие сроки",
        base(
            "Сроки",
            'personal == "task" && status == "open" && due',
            "due basis project",
            "due",
            False,
            6,
        ),
        "## В работе",
        base(
            "Активные",
            'personal == "project" && status == "Active"',
            "priority next",
            "priority",
            False,
        ),
        "## Повторить",
        "Достаточно выбрать одну тему. Дата проверки не является дедлайном.",
        base(
            "Очередь",
            'personal == "error" && status == "active" && review && date(review) <= today()',
            "review last_rating",
            "review",
            False,
            4,
        ),
        "## Разобрать",
        base(
            "Не завершено",
            'personal == "task" && (status == "deferred" || (status == "open" && '
            '(date(if(planned, planned, "2000-01-01")) < today())))',
            "planned due basis",
            "due",
            False,
            8,
        ),
        base("Вопросы", 'personal == "issue" && status == "active"', "basis next", limit=6),
        "## Решения",
        base(
            "Последние", 'personal == "decision" && status == "active"', "reason updated", limit=4
        ),
        "## На паузе",
        base("Паузы", 'personal == "project" && status == "Paused"', "last"),
        "## Цели",
        base(
            "Направления",
            'personal == "goal" && status == "active" && priority != 1',
            "progress",
            "priority",
            False,
        ),
        "## Изменения",
        base(
            "Последние записи",
            '(personal && personal != "guide") || type == "project-checkpoint"',
            "file.mtime",
            "file.mtime",
            True,
            7,
        ),
        "## Разделы",
        "[[99_System/Personal/Профиль|Профиль]] · [[99_System/Personal/План|Все задачи]] · "
        "[[99_System/Personal/Карьера|Карьера]] · [[99_System/Personal/Финансы|Финансы]] · "
        "[[99_System/Personal/Идеи|Идеи]] · [[99_System/Personal/Дневник|Дневник и зал]]",
    ]
    return "\n\n".join(sections) + "\n"
