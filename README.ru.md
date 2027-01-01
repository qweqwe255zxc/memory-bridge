# Memory Bridge

[English](README.md) · [Результаты проверок](docs/VERIFICATION.md)

Для быстрой проверки запустите `uv run --locked python scripts/demo.py` из корня проекта.
Два независимых процесса MCP сохранят и прочитают Demo во временном хранилище.
После завершения временная заметка удаляется. Для постоянной памяти используйте
отдельный vault и подключите Codex по инструкции ниже.


**Память проектов прямо из чата Codex:** «Сохрани итоги в проект X» → обычный
Markdown в Obsidian; в другом чате «Продолжим проект X» → последнее сохранённое
состояние, решения и следующие шаги. Обычные чаты автоматически не сохраняются.
[Настройка и повседневный сценарий](docs/CODEX_PROJECTS.md).

Рабочий локальный MVP долговременной памяти для ИИ на macOS Apple Silicon и
Python 3.12+. Знания хранятся в обычном Obsidian vault, доступны через CLI,
локальный MCP и read-only REST API. Для чтения, поиска и хранения не нужны
аккаунт ChatGPT/Claude или API-ключи.

Реализованы этапы 1–3: Markdown/frontmatter/wikilinks, SQLite FTS5, локальные
embeddings, гибридный поиск, контекст со ссылками и Memory Proposals. Дополнительно
реализованы история изменений, backup/restore и doctor. Импорт экспортов
ChatGPT/Claude отложен до получения реальных образцов, чтобы не угадывать схемы.

![Сохранение и восстановление Demo через MCP](docs/demo.gif)

## Язык заметок

По умолчанию новые шаблоны, заголовки итогов и представления Personal OS
создаются на английском. Для русского языка укажите `language = "ru"` в
`memory-bridge.toml` и перезапустите сервер. Если создаёте хранилище вручную,
используйте `memory init ./MemoryVault --language ru`. Существующие заметки
сохраняют свой текст. Поиск понимает оба языка при любой настройке.

## Установка одной командой на macOS

Скачайте и распакуйте [исходники v0.4.1](https://github.com/qweqwe255zxc/memory-bridge/releases/download/v0.4.1/Memory-Bridge-source.zip)
или выполните команды ниже.

```sh
git clone https://github.com/qweqwe255zxc/memory-bridge.git
cd memory-bridge
```

Нужны uv, Python 3.12 и доступная в терминале команда `codex`. Из корня чистой
копии исходников выполните

```sh
uv run --locked scripts/install_codex.py --setup
```

Команда установит зависимости, создаст `MemoryVault/` и конфиг, построит индекс,
подключит сервер с записью итогов проектов и установит навык. Проверьте путь
к хранилищу в ответе, перезапустите Codex и откройте новый чат.
Сохраните папку проекта на месте. Повторный запуск использует существующий
конфиг. Если есть переопределения `MEMORY_BRIDGE_VAULT` или `MEMORY_BRIDGE_CONFIG`,
уберите их перед запуском. Чужая регистрация, навык с другой привязкой
и непустой каталог без конфига требуют ручной проверки.

## Установка по шагам на macOS

```bash
# Если uv ещё не установлен:
brew install uv

cd "/путь/к/проекту"
uv sync --locked
uv run --locked python scripts/demo.py
uv run --locked memory --help
```

Зависимости закреплены в `uv.lock`; `.python-version` выбирает Python 3.12.
Система уже проверена на CPython 3.12.13, macOS arm64. Для базового FTS-поиска
достаточно `uv sync --locked` без ML-зависимостей. При использовании локальной
модели добавляйте `--extra semantic` к `uv sync/run` либо запускайте установленный
`.venv/bin/memory` напрямую.

## Первый запуск

Работайте в чистой копии. Уберите переопределения `MEMORY_BRIDGE_VAULT` и
`MEMORY_BRIDGE_CONFIG` из окружения запуска. Не используйте личный vault для тестов.
После инициализации см. [подключение и отключение Codex](README.md#connect-codex-manually-with-a-preview).


Для нового vault выполните команды ниже.

```bash
uv run memory init ./MemoryVault --git --language ru
uv run memory index
```

`init` создаёт папки профиля, проектов, обучения, решений, переписок, ресурсов и
системы; существующие файлы не заменяет. Если локального `memory-bridge.toml`
нет, создаёт его с путём нового vault. Существующий конфиг сохраняет.
`--git` инициализирует локальный репозиторий без remote и публикации.

Для существующего vault создайте `memory-bridge.toml`:

```toml
vault = "/path/to/your/Obsidian Vault"
language = "ru"
data_dir = ".memory-bridge/local"
embeddings = "none"
exclude = ["Private/**", "Secrets/**"]
```

Пути в TOML разрешаются относительно файла конфигурации. `data_dir` должен
находиться отдельно от vault. Если он не указан, используется отдельный каталог
для этого vault под `~/.local/share/memory-bridge/` (или `$XDG_DATA_HOME`).
Порядок выбора vault: `--vault`, затем `MEMORY_BRIDGE_VAULT`, затем TOML.
`--config` и `MEMORY_BRIDGE_CONFIG` позволяют выбрать другой конфиг.

Пример без настройки личных данных:

```bash
uv run memory --config examples/memory-bridge.example.toml index
uv run memory --config examples/memory-bridge.example.toml search "SQLite"
```

В `examples/MemoryVault` находятся явно вымышленные учебные записи. Пустые
шаблоны профиля исключены из поиска полем `memory_bridge: exclude`: уберите его
только после заполнения и проверки фактов. Система не сочиняет сведения о вас.

## Краткий контекст из графа Obsidian

«Продолжим Example» возвращает текущее состояние, решения и ближайшие шаги.
На вопрос «Почему в Example выбрали SQLite?» можно запросить только фрагменты
по теме и связанные с ними заметки. Попробуйте на учебных данных из исходников.

```bash
uv run --locked memory --config examples/memory-bridge.example.toml project context Example --compact
uv run --locked memory --config examples/memory-bridge.example.toml project context Example --topic SQLite
uv run --locked python scripts/graph_demo.py
```

Для своих заметок укажите в YAML одинаковое поле `project` и добавьте ссылки
вида `[[Решение]]`. При сохранении сессии проект уже указан. Граф учитывает
обратные ссылки, темы, теги, имена файлов и сохранённые коммиты. Для учебных
проектов достаточно заметок. Граф хранится в локальном индексе SQLite.
Устанавливать Graphify или запускать Obsidian не требуется.

В режиме `--compact` весь текст результата по умолчанию занимает до 2400 байт
UTF-8 вместе с цитатами и сводкой Git. `--topic` включает краткий режим,
поиск по теме и пропускает проверку Git. `--cross-project` разрешает добавить
связанные заметки других проектов. Без этих параметров доступна полная сводка
с историей. [Как читать результат](docs/CODEX_PROJECTS.md#compact-project-context).

Если к сохранённой сессии добавляли уточнения, сначала проверьте поле
`updates`. В нём одобренные дополнения идут от последнего к первому.
Заголовки внутри неподтверждённых идей остаются в разделе `unconfirmed`.

С обновлёнными инструкциями Codex начинает с краткой сводки. Если последней
сессии уже 14 суток, в `warnings` появятся её дата и возраст. В настройках
можно изменить срок через `project_stale_days`. Свежая регистрация проекта
не сбрасывает возраст сохранённой сессии.

Если подходящих источников нет, поиск по теме вернёт `no_match: true` и
пустой список `sources`. Для версий вида `v0.4.0` и отдельных идентификаторов
с цифрами или подчёркиванием требуется точное совпадение. Для смыслового поиска
порог косинусного сходства `semantic_min_score` по умолчанию равен 0,80 для E5
и 0,50 для Ollama. Значение можно задать в TOML в пределах от 0 до 1.
Чем выше порог, тем больше риск пропустить полезную перефразировку.

Команда `uv run --locked memory doctor` проверяет граф по файлам на диске.
В разделе `graph` список `isolated` показывает заметки без связей, `ambiguous`
показывает ссылки с несколькими возможными адресатами, а `duplicates`
группирует одинаковые тексты без учёта YAML. Это подсказки для ручной
проверки. Команда не редактирует заметки и не удаляет копии.

## Сравнение проекта с локальным Git

Попросите Codex «Зарегистрируй проект Библиотека
в текущей папке» или выполните команду в терминале.

```bash
memory project register "Библиотека" --workspace ../library --apply
```

Если папка является корнем рабочей копии Git, Memory Bridge спросит,
включить ли интеграцию. Отказ сохранит проект без Git. Для проектов без
репозитория вопроса не будет. Ответ запоминается локально и действует
сразу. Сбросить выбор можно командой `memory project git-forget "Библиотека"`.
Чтобы получить вопрос заново, повторите регистрацию с тем же путём.

Для ручной настройки добавьте в конец `memory-bridge.toml` точное имя проекта
и путь относительно конфига. Перезапустите клиент MCP. Ручная настройка
имеет приоритет.

```toml
[git_repositories]
"Библиотека" = "../library"
```

По просьбе «Сохрани итоги в проект Библиотека» в свойства заметки попадут
коммит, ветка и количество локальных изменений. При запросе «Продолжим проект
Библиотека» поле `git` покажет разницу между коммитами и состояние файлов.
У старых итогов без коммита будет `no_baseline`. Команда для проверки в терминале
— `memory project context "Библиотека"`.

Клиенту доступны заголовки последних коммитов и пути файлов. Подсказки
`git.review` указывают, какие решения и следующие шаги стоит перепроверить.
Задачи автоматически не закрываются. Подробности в [руководстве](docs/CODEX_PROJECTS.md#local-git-comparison).

## Создать заметку → найти → получить через MCP

```bash
uv run memory propose "Загрузил каталог в SQLite, добавляю экспорт CSV" \
  --title "Каталог книг" --tag catalog --source "user:подтверждено-мной"
# Скопируйте id из ответа.
uv run memory preview PROPOSAL_ID
uv run memory approve PROPOSAL_ID --yes
uv run memory index
uv run memory search "SQLite"
uv run memory get NOTE_ID
uv run memory mcp
```

Предложение не меняет vault. `approve` выполняет backup, проверяет исходную
версию, атомарно записывает заметку и сохраняет историю. Созданные записи имеют
id, type, created, updated, tags, source, confidence, status и sensitivity.
Confidence — метаданные уверенности, а не автоматическое доказательство факта.

MCP — процесс для клиента: последняя команда ждёт протокольные сообщения на stdin.
Инструкции и конфигурация Claude Desktop находятся в [docs/CLIENTS.md](docs/CLIENTS.md).
Для полностью читающего режима используйте `memory mcp --read-only`.
Общие изменения памяти проходят через предложения. Для проектных итогов
установщик Codex включает отдельное append-only сохранение по явному запросу
в чате; ручное подтверждение через терминал для него не требуется.

## Семантический и гибридный поиск

```bash
uv run --extra semantic memory model-download
```

Эта команда скачивает около 500 MB весов `intfloat/multilingual-e5-small` и
выводит commit revision. Данные vault при скачивании не отправляются.
Добавьте в TOML (заменив существующее значение `embeddings`):

```toml
embeddings = "sentence-transformers"
model_path = ".memory-bridge/models/multilingual-e5-small"
embedding_revision = "REVISION_FROM_MODEL_DOWNLOAD"
```

```bash
uv run --extra semantic memory index --embed
uv run --extra semantic memory search "Как выгрузить список книг?"
uv run --extra semantic memory search "SQLite" --tag catalog --source user \
  --updated-after 2026-01-01
```

Веса загружаются локально, inference работает на CPU без обращения к внешнему
API. Индекс хранит нормализованные векторы в SQLite; точный cosine scan
объединяется с BM25 через RRF. Для личного MVP это устраняет необходимость
нативного sqlite-расширения. Поддерживается и альтернативный локальный Ollama:
параметры есть в [примере конфигурации](examples/memory-bridge.example.toml).

Если настроена модель, поиск автоматически достраивает недостающие векторы
перед выдачей результатов. На большом хранилище первый запрос может занять
больше времени. Можно заранее выполнить `memory index --embed`. Поле
`missing_vectors` в `memory doctor` показывает, сколько фрагментов в индексе
осталось обработать для выбранной модели. Если модель недоступна, поиск
возвращает предупреждение и продолжает работать через FTS. Архивные и устаревшие
записи исключены по умолчанию. Для поиска по ним добавьте `--include-archived`.

Возможные фильтры: tags, category, project, source, updated_after, updated_before.
Результат содержит id, путь, исходные строки, Obsidian URI, metadata и фрагмент.
Backend возвращает источники, а не генерирует биографические утверждения.
Маленькая E5-модель ошибается на некоторых коротких межъязыковых запросах;
конкретный выявленный пример описан в [архитектуре](docs/ARCHITECTURE.md).

## Актуальность и ежедневная работа

```bash
uv run memory proposals
uv run memory conflicts
uv run memory update NOTE_ID \
  --changes '{"append":"Добавил экспорт из SQLite в CSV"}' --source "user:прогресс"
uv run memory preview PROPOSAL_ID
uv run memory approve PROPOSAL_ID --yes
uv run memory history PROPOSAL_ID
uv run memory reject OTHER_PROPOSAL_ID
uv run memory recent --limit 10
uv run memory projects
uv run memory watch --interval 5
```

`append` добавляет датированный этап, сохраняя прежний. Для завершённой записи
можно предложить `{"status":"completed"}`; поддерживаются также `active`,
`outdated`, `archived`. Похожие записи помечаются для проверки дубликатов и
возможных конфликтов; MVP не выдаёт такую эвристику за логическое доказательство.
Если файл менялся после предложения, автоматическое применение блокируется.

Переносимый контекст для любого чата:

```bash
uv run --extra semantic memory context "Продолжить работу над каталогом" --token-budget 3000
uv run --extra semantic memory context "Продолжить работу над каталогом" --write-ai-context
```

Первая команда пишет Markdown в stdout. Вторая явно обновляет только
генерируемый `99_System/AI_Context.md`, сохраняя backup и журнал. Произвольный
пользовательский файл с таким именем не перезаписывается. Документ исключён из
индекса для предотвращения повторной индексации собственного контекста.
Лимит контекста задаёт размер Markdown в байтах UTF-8. Если лучший результат
слишком большой, сначала убираются метаданные. При нехватке места остаётся
отрывок вокруг совпадения со ссылкой на показанные строки. Полную заметку
можно прочитать через `memory_get`.

## Резервное копирование и восстановление

```bash
uv run memory backup
uv run memory doctor
uv run memory restore /absolute/backup.zip ./RestoredMemory
```

Копии находятся в `data_dir/backups`, автоматически не удаляются и не публикуются.
В них входят Markdown, вложения, `.obsidian`, приватные записи и snapshot
`state.sqlite3`. Symlinks и `.git` исключены. Manifest SHA-256 и CRC проверяются
при восстановлении; doctor проверяет последнюю копию и предупреждает о давности.
ZIP не зашифрован: храните его на защищённом диске.

Restore создаёт **новый** каталог с `vault/`, даже если хранилище пустое.
Если в копии нет `state.sqlite3`, команда вернёт `state: null`.
Укажите путь `RestoredMemory/vault` в новом конфиге, создайте пустой `data_dir`,
поместите туда `state.sqlite3`, если он был в копии, и выполните
`memory --config NEW_CONFIG index --embed`. Старый индекс копировать
не нужно. Не смешивайте состояния разных vault.

Для имён файлов с обратной косой чертой используется формат архива версии 2.
Такую копию восстанавливайте обновлённым Memory Bridge на macOS или Linux.
Если `doctor` обнаружил в старой копии недопустимый путь с обратной косой чертой,
создайте новую копию из исходного хранилища.

`index.sqlite3` можно перестроить. **`state.sqlite3` удалять нельзя**: там
предложения и версии до/после редактирования. Журнал `memory history` позволяет
посмотреть прежний текст, даже если новое знание заменило старый этап.

Doctor проверяет frontmatter, повторы id, wikilinks, SQLite integrity/foreign keys,
согласованность файлов с индексом, незавершённые операции и последнюю копию.
Для ссылок на вложения он проверяет имя файла с расширением, путь от корня
хранилища или путь относительно заметки. Содержимое вложений не индексируется.
При прерывании approve повторная команда восстанавливает подготовленную операцию
по хешам; при несовместимом изменении требуется ручная проверка истории.

Для ручного локального версионирования vault:

```bash
git -C /path/to/vault add .
git -C /path/to/vault commit -m "Update memory"
```

Перед commit просмотрите состав файлов. Никаких remote и push система не создаёт.
Реальный vault, настройки, веса, БД и backup исключены из репозитория приложения.

## Проверки

```bash
uv run --extra semantic ruff check src tests scripts
uv run --extra semantic pytest -q
MEMORY_BRIDGE_TEST_MODEL="$PWD/.memory-bridge/models/multilingual-e5-small" \
  uv run --extra semantic pytest -q
uv run --extra semantic python scripts/smoke.py \
  --model .memory-bridge/models/multilingual-e5-small
uv build
```

Без `MEMORY_BRIDGE_TEST_MODEL` проверки настоящей модели пропускаются, остальные
работают без сети и без весов. Smoke использует отдельный временный vault и
реальные CLI/MCP-процессы, проверяет создание, подтверждение, поиск, чтение,
backup/restore и doctor; личные заметки не меняет.

Результаты выполнения — [docs/VERIFICATION.md](docs/VERIFICATION.md).

## Структура и ограничения

```text
src/memory_bridge/   конфигурация, vault, индекс, embeddings, proposals, backup, CLI, MCP, API
tests/              критические сценарии, безопасность, concurrency, crash recovery, MCP
scripts/smoke.py     полный вертикальный сценарий
examples/           Obsidian vault и TOML-конфигурация
docs/               архитектура, подключения, фактические проверки
```

Подробнее: [архитектура и ограничения](docs/ARCHITECTURE.md),
[подключение клиентов](docs/CLIENTS.md).
Локальный stdio MCP не подключается автоматически к браузерному или мобильному
ChatGPT/Claude. В этом MVP remote MCP/OAuth/tunnel не реализованы; перенос
`AI_Context.md` доступен независимо от провайдера. Фактические механизмы OpenAI
описаны в [официальной документации](https://developers.openai.com/api/docs/guides/tools-connectors-mcp).

Импорт JSON/ZIP и извлечение знаний из переписок — следующий этап после изучения
реальных файлов экспорта. Нет скрытого обращения к LLM API, автоматического
сбора истории из аккаунтов, произвольного выполнения команд или удаления исходников.

## Лицензия

[MIT](LICENSE). Веса моделей в поставку не входят.
