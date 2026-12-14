"""English source strings and optional Russian translations, scoped to each vault."""

from collections.abc import Callable


def translator(language: str) -> Callable[[str], str]:
    def translate(message: str) -> str:
        return RUSSIAN.get(message, message) if language == "ru" else message

    return translate


RUSSIAN = {
    "  \n**Priority**  ": "  \n**Приоритет**  ",
    "# Today": "# Сегодня",
    "## Changes": "## Изменения",
    "## Decisions": "## Решения",
    "## Focus": "## Главное",
    "## Goals": "## Цели",
    "## In progress": "## В работе",
    "## Latest saved session": "## Последняя сохранённая сессия",
    "## My notes": "## Мои заметки",
    "## Paused": "## На паузе",
    "## Practice": "## Повторить",
    "## Resources": "## Материалы",
    "## Sections": "## Разделы",
    "## To review": "## Разобрать",
    "## Today’s plan": "## План на сегодня",
    "## Upcoming deadlines": "## Ближайшие сроки",
    "**Goal**  ": "**Цель**  ",
    "**Source**  ": "**Источник**  ",
    "**Technology**  ": "**Технологии**  ",
    (
        "> [!tip] In Codex\n> “What’s on today?” uses your available time. “Let’s "
        "practice” gives you one question. “Review my day” records what you "
        "accomplished."
    ): (
        "> [!tip] В Codex\n> «Что сегодня?» учитывает доступное время. «Давай "
        "повторение» даёт одно новое условие. «Итоги дня» сохраняет то, что получилось."
    ),
    "> [!tip] Next step · ": "> [!tip] Следующий шаг · ",
    "A card already exists for this project": "Для проекта уже есть карточка",
    "A project or area is required": "Нужен проект или область",
    "A record key is required": "Нужен ключ",
    "Action": "Действие",
    "Active": "Активные",
    "Actual": "По факту",
    "Actual minutes": "Факт, мин",
    "Add goals, deadlines and completion criteria.": (
        "Добавьте цели, сроки и критерии завершения."
    ),
    "Alternatives": "Альтернативы",
    "Amount": "Сумма",
    ("An empty list means nothing is scheduled today. Missed tasks remain under “To review”."): (
        "Пустой список означает, что на сегодня ничего не назначено. Пропущенные "
        "задачи остаются в разделе «Разобрать»."
    ),
    "Archive conflict": "Конфликт архива",
    "Area": "Область",
    "Areas": "Направления",
    "Attempts": "Попытки",
    "Audience": "Аудитория",
    "Author": "Автор",
    "Available minutes": "Доступно, мин",
    "Basis": "Основание",
    "Blocker": "Что мешает",
    "Category": "Раздел",
    "Cause": "Категория причины",
    "Changes include imports. An empty result can mean that work was not recorded.": (
        "Изменения файлов включают импорт. Пустая выборка не означает отсутствия работы."
    ),
    "Changing project identity requires a separate migration": (
        "Смена идентичности проекта требует отдельной миграции"
    ),
    "Check on": "Сверить",
    "Check the attempt date": "Проверьте дату попытки",
    "Check the project name and status": "Проверьте имя и статус проекта",
    "Completed": "Что сделано",
    "Completed and verified": "Сделано и проверено",
    "Completion criteria": "Критерий завершения · ориентир",
    "Complexity": "Сложность",
    "Confidence": "Достоверность",
    "Confirm available time, commitments, travel and rest": (
        "Уточнить свободное окно, дорогу, занятия, вождение, зал, сон и отдых"
    ),
    "Currency": "Валюта",
    "Current state": "Текущее состояние",
    "Date": "Дата",
    "Deadlines": "Сроки",
    "Decisions": "Принятые решения",
    "Demand": "Спрос",
    "Due": "Срок",
    "Duplicate record IDs": "Конфликт идентификаторов",
    "Energy": "Энергия",
    "Enter the actual amount and currency": "Нужны фактическая сумма и валюта",
    "Entry": "Запись",
    "Evidence": "Подтверждение",
    "Expected a Forma workout log": "Ожидается журнал Форма",
    "Expected a list": "Нужен список",
    "Expected a list of strings": "Ожидается список строк",
    "Expected a string for {key}": "Нужна строка {key}",
    "Explanation": "Пояснение",
    "File changed": "Файл изменился",
    "Files, repositories and links": "Файлы, репозитории и ссылки",
    "Goal": "Цель",
    "Group": "Группа",
    "History": "История",
    "How to check": "Как проверить",
    "Include only information you want to share.": (
        "Заполните только те сведения, которыми хотите делиться."
    ),
    "Interest": "Интерес",
    "Invalid field value": "Недопустимое значение",
    "Invalid task status": "Статус задачи",
    "Last action": "Последнее действие",
    "Last result": "Последний результат",
    "Last significant action": "Последнее значимое действие",
    "List your confirmed preferences.": "Запишите подтверждённые предпочтения.",
    "MVP cost": "Стоимость MVP",
    "Minutes": "Мин",
    "Multiple projects match. Specify the project name.": "Несколько проектов. Уточните имя.",
    "My attempt": "Моя попытка",
    "Next review": "Следующая проверка",
    "Next step": "Следующий шаг",
    "Next steps": "Следующие шаги",
    "No information": "Нет сведений",
    "No source directory specified.": "Путь к исходникам не установлен.",
    "Not specified": "Не установлены",
    "Note boundary missing. Inspect the file before editing": (
        "Граница заметки пропала, проверьте вручную"
    ),
    "Note too long": "Слишком длинная заметка",
    "On hold": "Паузы",
    "Open": "Открыть",
    "Open question": "Открытый вопрос",
    "Open questions and blockers": "Проблемы и открытые вопросы",
    "Origin": "Происхождение",
    "Path unavailable": "Путь недоступен",
    "Pick one topic. The review date is a reminder, not a deadline.": (
        "Достаточно выбрать одну тему. Дата проверки не является дедлайном."
    ),
    "Planned": "План",
    "Planned minutes": "План, мин",
    "Possible secret or external attachment. Write rejected.": (
        "Возможный секрет или внешнее вложение. Запись отклонена."
    ),
    "Practice attempts": "Самопроверки",
    "Priorities": "Приоритеты",
    "Priority": "Приоритет",
    "Progress": "Прогресс",
    "Project": "Проект",
    "Project goal": "Цель проекта",
    ("Provide a confirmed decision and its reason, or state that the reason is unknown"): (
        "Только подтверждённое решение с причиной или отметкой о её отсутствии"
    ),
    "Provide a rating and a unique attempt_id": "Нужны результат и уникальный attempt_id",
    "Provide a short title": "Укажите краткое название",
    "Provide a stable key and source": "Нужен стабильный ключ и источник",
    "Provide the duration of each commitment in minutes": (
        "blocks — длительность обязательств в минутах"
    ),
    "Question or problem": "Условие или проблема",
    "Questions": "Вопросы",
    "Queue": "Очередь",
    "Reason": "Причина",
    "Reason to pay": "Причина платить",
    "Recent": "Последние",
    "Recent entries": "Последние записи",
    "Record changed or already exists. Fetch the latest digest with get": (
        "Запись изменилась или уже есть. Сначала получите get и digest"
    ),
    "Record fields are required": "Нужны свойства записи",
    "Record not found": "Запись не найдена",
    "Recovery": "Восстановление",
    "Refresh the index first": "Сначала обновите индекс",
    "Remaining work": "Осталось",
    "Repetitions": "Повторений",
    "Required field: ": "Заполните ",
    "Rescheduled dates": "Переносы",
    "Reserved field {key}": "Недоступное свойство {key}",
    "Result": "Результат",
    "Review": "Проверка",
    "Risks": "Риски",
    "Run `memory context 'topic' --write-ai-context` to build a context file.": (
        "Создайте контекст: memory context 'тема' --write-ai-context"
    ),
    "Save the hypothesis separately": "Сохраните гипотезу отдельно",
    "Source": "Источник",
    "Source files": "Исходники",
    "Specify an error category": "Нужна категория ошибки",
    "Specify available time in minutes": "available должен быть в минутах",
    "Specify the basis for this record": "Укажите основание записи",
    "Specify the origin of the work": "Укажите происхождение работы",
    "Stage": "Этап",
    "Start": "Начало",
    "Start date is after end date": "Начало позже конца периода",
    "Status": "Состояние",
    "Subject": "Предмет",
    "Summary": "Итог",
    "Target": "Ориентир",
    "Tasks and decisions": "Задачи и решения",
    "This attempt ID is already in use": "Такой номер попытки уже есть",
    "This key is in use": "Ключ занят",
    "To verify": "Проверить",
    "Today": "На сегодня",
    "Too many properties": "Слишком много свойств",
    "Topic": "Тема",
    "Travel time in minutes": "Дорога, мин",
    "Type": "Тип",
    "Unconfirmed ideas": "Предположения: не подтверждены",
    "Undecided": "Не определён",
    "Unfinished": "Не завершено",
    "Unknown Personal OS query": "Неизвестный запрос Personal OS",
    "Unknown project": "Неизвестный проект",
    "Unknown record type": "Неизвестный тип записи",
    "Updated": "Изменено",
    "Use YYYY-MM-DD for dates": "Дата нужна в формате ГГГГ-ММ-ДД",
    "Use a plain HTTPS repository URL": "Укажите чистую HTTPS-ссылку на репозиторий",
    "Use absolute paths": "Нужны абсолютные пути",
    "Use the exact project name from its card": "Сначала выберите точное имя карточки проекта",
    "Validation result": "Результат проверки",
    "Verified": "Проверено",
    "When": "Когда",
    "Why": "Почему",
    "Workload in minutes": "Нагрузка, мин",
    "[Repository](": "[Репозиторий](",
    (
        "[[99_System/Personal/Guide|Guide]] · [[99_System/Personal/Projects|All "
        "projects]] · [[99_System/Personal/Study|Mistakes]] · "
        "[[99_System/Personal/Decisions|Decisions]] · "
        "[[99_System/Personal/Reviews|Reviews]]"
    ): (
        "[[99_System/Personal/Как пользоваться|Как пользоваться]] · "
        "[[99_System/Personal/Проекты|Все проекты]] · "
        "[[99_System/Personal/Учёба|Ошибки]] · [[99_System/Personal/Решения|Решения]] "
        "· [[99_System/Personal/Обзоры|Обзоры]]"
    ),
    (
        "[[99_System/Personal/Profile|Profile]] · [[99_System/Personal/Plan|All "
        "tasks]] · [[99_System/Personal/Career|Career]] · "
        "[[99_System/Personal/Finance|Finance]] · [[99_System/Personal/Ideas|Ideas]] · "
        "[[99_System/Personal/Journal|Journal and workouts]]"
    ): (
        "[[99_System/Personal/Профиль|Профиль]] · [[99_System/Personal/План|Все "
        "задачи]] · [[99_System/Personal/Карьера|Карьера]] · "
        "[[99_System/Personal/Финансы|Финансы]] · [[99_System/Personal/Идеи|Идеи]] · "
        "[[99_System/Personal/Дневник|Дневник и зал]]"
    ),
    "[[Dashboard|Home]]  ·  ": "[[Dashboard|Главная]]  ·  ",
    "estimate": "оценка",
    "median": "медиана",
    "reported": "со слов",
    "session summary": "итоги сессии",
    "suggestion": "предложение",
    "unscheduled": "без даты",
    "unset": "не задан",
    "unspecified": "не установлена",
}
