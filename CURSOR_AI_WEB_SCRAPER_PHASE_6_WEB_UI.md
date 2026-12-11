# Phase 6 --- Local Web UI

## 1. Цель фазы

Добавь к существующему AI Web Learning Scraper локальный Web UI,
работающий поверх уже реализованного Python Core.

Эта фаза выполняется **только после стабилизации Phase 1--5**. Не
переносить scraping, extraction, OCR, Vision или rendering-логику во
frontend и не дублировать её в HTTP-слое.

Целевая архитектура:

``` text
Browser
   │
   ▼
Local Web UI
   │
   ▼
HTTP / WebSocket or SSE
   │
   ▼
FastAPI
   │
   ▼
Application Service
   │
   ▼
Existing Core
   │
   ├── Acquisition
   ├── Extraction
   ├── Media
   ├── OCR
   ├── Vision
   ├── Document
   └── Rendering
```

FastAPI в этой фазе используется исключительно как локальный
transport/API layer между GUI и существующим Core.

Основной CLI должен продолжать работать независимо от Web UI.

------------------------------------------------------------------------

# 2. Основные пользовательские сценарии

Web UI должен поддерживать следующие сценарии.

## 2.1 Обработка одного URL

Пользователь:

1.  открывает локальный Web UI;
2.  вставляет URL;
3.  выбирает output directory;
4.  при необходимости изменяет параметры обработки;
5.  нажимает `Start`;
6.  видит прогресс обработки;
7.  получает Markdown и PDF;
8.  может просмотреть результат непосредственно в интерфейсе.

------------------------------------------------------------------------

## 2.2 Обработка нескольких URL

Пользователь должен иметь возможность:

-   добавить несколько URL вручную;
-   вставить список URL;
-   загрузить `.txt` файл со списком URL;
-   удалить отдельный URL;
-   менять порядок URL до запуска.

Порядок должен сохраняться при формировании course-level документа.

------------------------------------------------------------------------

## 2.3 Просмотр результата

После завершения обработки пользователь должен видеть:

``` text
CONTENT
DOCUMENT
INSPECTOR
```

где:

-   `CONTENT` --- список обработанных страниц/разделов;
-   `DOCUMENT` --- Markdown/HTML preview;
-   `INSPECTOR` --- metadata и provenance выбранного элемента.

------------------------------------------------------------------------

## 2.4 Контроль качества

Пользователь должен видеть:

-   extraction warnings;
-   missing images;
-   OCR failures;
-   VLM failures;
-   подозрительно высокий процент удалённого текста;
-   uncertainty, возвращённые Vision model.

Ошибки enrichment-компонентов не должны блокировать просмотр готового
документа.

------------------------------------------------------------------------

# 3. UX-концепция

Основной экран до запуска:

``` text
┌───────────────────────────────────────────────────────────────┐
│ Learning Scraper                             Settings ⚙       │
├──────────────────┬────────────────────────────────────────────┤
│ PROJECT          │ New import                                 │
│                  │                                            │
│ Previous runs    │ URL                                        │
│                  │ ┌────────────────────────────────────────┐ │
│                  │ │ https://...                            │ │
│                  │ └────────────────────────────────────────┘ │
│                  │                                            │
│                  │ [ + Add URL ]     [ Import URL list ]      │
│                  │                                            │
│                  │ Options                                    │
│                  │                                            │
│                  │ Browser        Auto                        │
│                  │ OCR            Auto                        │
│                  │ Diagram AI     Auto                        │
│                  │ Language       Auto                        │
│                  │                                            │
│                  │             [ Start ]                      │
└──────────────────┴────────────────────────────────────────────┘
```

Во время обработки:

``` text
┌───────────────────────────────────────────────────────────────┐
│ Learning Scraper                                             │
├──────────────────┬────────────────────────────────────────────┤
│ DOCUMENTS        │ PROCESS                                    │
│                  │                                            │
│ ✓ Introduction   │ Fetch       ●────────── ✓                  │
│ ● Architecture   │ Extract     ●────────── ✓                  │
│ ○ Storage        │ Media       ●────────── ✓  17              │
│ ○ Deployment     │ OCR         ●────────── ✓   5              │
│                  │ Vision      ●───────○      2/4             │
│                  │ Build       ○                              │
│                  │ PDF         ○                              │
│                  │                                            │
│                  │ Current: diagram_003.png                    │
│                  │                                            │
│                  │ ███████████████████░░░░ 72%                │
└──────────────────┴────────────────────────────────────────────┘
```

После завершения:

``` text
┌───────────────────────────────────────────────────────────────┐
│ Architecture                           ✓ Processing completed │
├─────────────────┬─────────────────────────────┬───────────────┤
│ CONTENT         │ DOCUMENT                    │ INSPECTOR     │
│                 │                             │               │
│ Introduction    │ # Architecture              │ SOURCE        │
│ Components      │                             │ URL: ...      │
│ Storage         │ Some educational text...    │               │
│ Deployment      │                             │ LANGUAGE      │
│                 │ ┌─────────────────────────┐ │ English       │
│                 │ │      diagram.png        │ │               │
│                 │ └─────────────────────────┘ │ MEDIA         │
│                 │                             │ PNG 1920×1080 │
│                 │ AI description...           │               │
│                 │                             │ OCR ✓         │
│                 │                             │ VISION ✓      │
├─────────────────┴─────────────────────────────┴───────────────┤
│ Markdown │ Preview │ Source │ Metadata      [Open PDF] [MD]   │
└───────────────────────────────────────────────────────────────┘
```

------------------------------------------------------------------------

# 4. Технологический подход

Использовать:

``` text
FastAPI
```

как локальный API layer.

Frontend должен быть лёгким.

Предпочтительный вариант для первой реализации:

``` text
FastAPI
+ Jinja2
+ HTMX
+ небольшой vanilla JavaScript
+ CSS
```

Не использовать React/Vue/Svelte в первой версии без объективной
необходимости.

Причины:

-   инструмент локальный;
-   один пользователь;
-   нет необходимости в сложном client-side state management;
-   минимальный build pipeline;
-   отсутствие обязательного Node/npm toolchain;
-   проще packaging;
-   проще поддержка.

Если при реализации конкретного UX выяснится, что HTMX существенно
ограничивает интерфейс, сначала зафиксируй проблему и предложи изменение
архитектуры. Не мигрируй автоматически на SPA framework.

------------------------------------------------------------------------

# 5. Архитектурная граница

GUI не должен напрямую импортировать внутренние implementation modules:

``` text
acquisition
extraction
ocr
vision
rendering
```

Создать application layer:

``` text
src/ai_web_scraper/application/
```

Например:

``` text
application/
├── __init__.py
├── service.py
├── jobs.py
├── events.py
└── dto.py
```

GUI работает через:

``` python
ApplicationService
```

CLI также желательно постепенно перевести на тот же application layer.

Целевая зависимость:

``` text
CLI ─────┐
         │
Web UI ──┼──→ ApplicationService ──→ Core
         │
Tests ───┘
```

Не должно быть:

``` text
Web route → Crawl4AI
Web route → PaddleOCR
Web route → Qwen
Web route → WeasyPrint
```

------------------------------------------------------------------------

# 6. Job model

Обработка URL может занимать значительное время.

HTTP request не должен ждать завершения всего pipeline.

Создать локальную модель job:

``` python
Job
```

Минимальные поля:

``` text
id
status
created_at
started_at
finished_at

urls
output_path
configuration

current_url
current_stage
progress

warnings
errors

result
```

Статусы:

``` text
PENDING
RUNNING
COMPLETED
COMPLETED_WITH_WARNINGS
FAILED
CANCELLED
```

------------------------------------------------------------------------

# 7. Локальная очередь задач

Не использовать:

-   Celery;
-   Redis;
-   RabbitMQ.

Для одного пользователя достаточно in-process execution.

Допустимо использовать:

``` text
asyncio
ThreadPoolExecutor
ProcessPoolExecutor
```

в зависимости от характера существующего Core.

Нельзя блокировать event loop тяжёлыми OCR/VLM операциями.

Спроектировать executor boundary для CPU/GPU-heavy операций.

Одновременно по умолчанию выполнять только один scraping job.

Позже concurrency можно сделать configurable.

------------------------------------------------------------------------

# 8. Progress events

Core/Application layer должен публиковать события прогресса.

Пример:

``` python
ProgressEvent(
    job_id="...",
    stage="OCR",
    current=3,
    total=7,
    message="Processing diagram_003.png"
)
```

Минимальные stages:

``` text
FETCH
EXTRACT
MEDIA
OCR
VISION
BUILD
PDF
DONE
```

Frontend не должен вычислять прогресс самостоятельно.

------------------------------------------------------------------------

# 9. Real-time updates

Для передачи progress updates использовать один из вариантов:

1.  Server-Sent Events --- предпочтительно;
2.  WebSocket --- если SSE недостаточно.

Для текущего use case сначала использовать SSE.

Endpoint примерно:

``` text
GET /api/jobs/{job_id}/events
```

События:

``` text
job_started
stage_started
stage_progress
warning
stage_completed
job_completed
job_failed
```

Пример payload:

``` json
{
  "type": "stage_progress",
  "job_id": "...",
  "stage": "VISION",
  "current": 2,
  "total": 4,
  "message": "Analyzing diagram_003.png"
}
```

------------------------------------------------------------------------

# 10. API

Минимальный API:

``` text
POST   /api/jobs
GET    /api/jobs/{id}
GET    /api/jobs/{id}/events
POST   /api/jobs/{id}/cancel

GET    /api/jobs/{id}/documents
GET    /api/jobs/{id}/documents/{document_id}

GET    /api/jobs/{id}/assets/{asset_id}
GET    /api/jobs/{id}/metadata

GET    /api/config
PUT    /api/config
```

API является внутренним локальным интерфейсом.

Не проектировать публичную multi-user API platform.

------------------------------------------------------------------------

# 11. Создание job

Пример:

``` json
POST /api/jobs
{
  "urls": [
    "https://example.com/lesson-1",
    "https://example.com/lesson-2"
  ],
  "output_path": "~/Documents/Course",
  "options": {
    "browser": "auto",
    "ocr": "auto",
    "vision": "auto",
    "language": "auto"
  }
}
```

Ответ:

``` json
{
  "job_id": "...",
  "status": "PENDING"
}
```

------------------------------------------------------------------------

# 12. Main screen

Главный экран должен содержать:

## Source

-   поле URL;
-   `Add URL`;
-   multiline paste;
-   импорт `.txt`;
-   список URL;
-   reorder;
-   delete.

## Output

-   output directory;
-   название проекта/course.

## Processing options

``` text
Browser
Auto / Always / Never

OCR
Auto / On / Off

Vision
Auto / On / Off

Language
Auto / explicit language
```

Advanced settings спрятать в отдельный expandable section.

Не перегружать основной экран техническими параметрами.

------------------------------------------------------------------------

# 13. Settings

Settings screen должен отображать:

## General

-   default output directory;
-   cache directory;
-   browser mode;
-   language.

## OCR

-   enabled;
-   language;
-   model/config status.

## Vision

-   enabled;
-   model;
-   backend;
-   model availability.

## Rendering

-   CSS template;
-   PDF page size.

## Storage

-   cache size;
-   clear cache.

Показывать status локальных dependencies.

Например:

``` text
Playwright      ✓ Ready
PaddleOCR       ✓ Ready
Qwen2.5-VL      ✓ Available
WeasyPrint      ✓ Ready
```

Если компонент недоступен, объяснять последствия.

Например:

``` text
Qwen2.5-VL unavailable

Diagrams will still be preserved, but semantic
AI descriptions will not be generated.
```

------------------------------------------------------------------------

# 14. Processing screen

Показывать:

-   общий progress;
-   текущий URL;
-   текущий stage;
-   количество media;
-   количество OCR items;
-   количество Vision items;
-   warnings;
-   elapsed time.

Не показывать пользователю тысячи внутренних debug messages по
умолчанию.

Добавить:

``` text
Show technical log
```

для раскрытия подробного лога.

------------------------------------------------------------------------

# 15. Document workspace

После завершения перейти к workspace:

``` text
Content | Document | Inspector
```

## Content panel

Показывает:

-   список страниц;
-   title;
-   status;
-   warnings.

Например:

``` text
✓ Introduction
✓ Architecture
⚠ Deployment
✓ Summary
```

Нажатие выбирает документ.

------------------------------------------------------------------------

# 16. Document panel

Поддержать вкладки:

``` text
Preview
Markdown
Source
```

## Preview

Рендерить итоговый Markdown как HTML.

Preview должен использовать тот же или максимально близкий CSS, который
используется при PDF rendering.

## Markdown

Показывать canonical `document.md`.

На Phase 6 Markdown можно сделать read-only.

Не реализовывать полноценный Markdown editor, если он не нужен для
базового GUI.

## Source

Показывать сохранённый `source.html`.

Source view должен быть read-only.

Не выполнять JavaScript из сохранённого HTML.

------------------------------------------------------------------------

# 17. Inspector

Inspector --- ключевой элемент интерфейса для контроля provenance.

При выборе изображения показывать:

``` text
SOURCE

Original URL
Original filename
Original MIME
Original dimensions

NORMALIZED

Local filename
PNG dimensions
SHA-256

CONTENT

Original alt
Original caption

OCR

Engine
Language
Extracted text

VISION

Model
Description
Visible text
Relationships
Uncertainties
```

Пример:

``` text
Original
architecture.svg

Normalized
diagram_003.png
1920 × 1080

OCR
✓ PaddleOCR

Vision
Qwen2.5-VL-7B

Description
API Gateway routes requests...

Uncertainties
• Label near Service B partially unreadable
```

------------------------------------------------------------------------

# 18. AI provenance в Preview

AI-generated descriptions должны визуально отличаться от исходного
контента.

Например:

``` text
┌────────────────────────────────────────────┐
│ AI DESCRIPTION                             │
│                                            │
│ The diagram shows...                       │
│                                            │
│ Qwen2.5-VL-7B                              │
└────────────────────────────────────────────┘
```

Не смешивать AI-generated description с оригинальным caption.

------------------------------------------------------------------------

# 19. Warnings

Warnings должны быть видимыми, но не превращать весь job в FAILED.

Примеры:

``` text
⚠ 2 images could not be downloaded

⚠ OCR failed for diagram_004.png

⚠ Vision analysis unavailable

⚠ Extraction removed 61% of candidate text
```

Нажатие на warning должно по возможности открывать связанный
документ/asset.

------------------------------------------------------------------------

# 20. Работа с результатами

После завершения предоставить действия:

``` text
Open PDF
Open Markdown
Open Folder
```

Для multi-page job:

``` text
Open Combined PDF
Open Combined Markdown
```

Не копировать файлы в отдельное GUI storage.

GUI должен ссылаться на canonical output существующего pipeline.

------------------------------------------------------------------------

# 21. История запусков

Добавить простую локальную историю последних jobs.

Не использовать PostgreSQL.

Допустимые варианты:

``` text
SQLite
```

или:

``` text
JSON metadata files
```

Для Phase 6 предпочтительно SQLite, если история действительно
реализуется как searchable UI state.

Хранить:

-   job ID;
-   created_at;
-   URLs;
-   output path;
-   status;
-   title;
-   warnings count.

Не хранить дубликаты документов внутри БД.

Output files остаются в filesystem.

------------------------------------------------------------------------

# 22. Безопасность локального Web UI

По умолчанию сервер должен слушать только:

``` text
127.0.0.1
```

Не:

``` text
0.0.0.0
```

Не делать Web UI доступным из локальной сети без явного параметра
пользователя.

Не добавлять authentication в MVP, если UI доступен только через
localhost.

Не разрешать arbitrary filesystem paths через HTTP endpoints без
проверки.

Все file-serving endpoints должны работать только внутри разрешённых
output/cache directories.

Защититься от path traversal:

``` text
../../
```

------------------------------------------------------------------------

# 23. Работа с URL

Валидировать URL.

Разрешать:

``` text
http
https
```

Не разрешать через scraping endpoint:

``` text
file://
ftp://
javascript:
data:
```

Если существующий Core поддерживает локальные файлы, сделать для них
отдельный explicit workflow, а не URL field.

------------------------------------------------------------------------

# 24. Browser session / авторизация

Если Core уже поддерживает Playwright session state, GUI должен
позволять выбрать сохранённую session.

Например:

``` text
Browser session
[ Default ▼ ]
```

Не показывать cookies в UI.

Не хранить credentials в job history.

Если понадобится interactive login, реализовать его отдельной
последующей задачей, а не смешивать с основной Phase 6.

------------------------------------------------------------------------

# 25. Frontend structure

Пример:

``` text
src/ai_web_scraper/web/
├── __init__.py
├── app.py
├── routes/
│   ├── pages.py
│   ├── jobs.py
│   ├── documents.py
│   └── settings.py
├── templates/
│   ├── base.html
│   ├── index.html
│   ├── job.html
│   ├── workspace.html
│   ├── settings.html
│   └── partials/
│       ├── progress.html
│       ├── warnings.html
│       ├── document_list.html
│       └── inspector.html
└── static/
    ├── css/
    │   └── app.css
    └── js/
        └── app.js
```

API:

``` text
src/ai_web_scraper/api/
├── __init__.py
├── router.py
└── schemas.py
```

Application layer:

``` text
src/ai_web_scraper/application/
├── service.py
├── jobs.py
├── events.py
└── dto.py
```

Не дублировать domain models, если существующие Pydantic models уже
подходят.

------------------------------------------------------------------------

# 26. Запуск

Добавить команду:

``` bash
ai-scraper ui
```

Она должна:

1.  запустить FastAPI локально;
2.  выбрать свободный localhost port;
3.  вывести URL;
4.  автоматически открыть default browser.

Пример:

``` text
AI Learning Scraper

Local UI:
http://127.0.0.1:8765

Press Ctrl+C to stop.
```

Дополнительно:

``` bash
ai-scraper ui --port 8765
```

------------------------------------------------------------------------

# 27. Graceful shutdown

При закрытии сервера:

-   перестать принимать новые jobs;
-   корректно обработать running job;
-   сохранить status;
-   закрыть Playwright/browser resources;
-   закрыть executors;
-   закрыть SQLite connection при наличии.

Не оставлять orphan browser processes.

------------------------------------------------------------------------

# 28. Cancel job

Пользователь должен иметь кнопку:

``` text
Cancel
```

Cancellation должна быть cooperative.

После отмены:

``` text
status = CANCELLED
```

Уже созданные `source.html`, images или partial artifacts можно оставить
для debugging, но они не должны отображаться как завершённый документ.

------------------------------------------------------------------------

# 29. Responsive layout

Основной target --- desktop browser.

Оптимизировать интерфейс прежде всего для:

``` text
1280 px+
```

Поддержка мобильного интерфейса не является приоритетом.

При узком окне Inspector можно скрывать в drawer/panel.

------------------------------------------------------------------------

# 30. Visual principles

Интерфейс должен быть:

-   минималистичным;
-   document-oriented;
-   без dashboard overload;
-   без декоративных графиков;
-   без ненужных animations;
-   с чётким отображением состояния pipeline.

Основные визуальные состояния:

``` text
pending
running
success
warning
failed
cancelled
```

Не использовать цвет как единственный способ передачи статуса ---
добавлять icon/text.

------------------------------------------------------------------------

# 31. Accessibility

Минимально обеспечить:

-   semantic HTML;
-   labels для form controls;
-   keyboard navigation;
-   visible focus;
-   достаточный contrast;
-   status text вместе с цветом;
-   `aria-live` для progress/status updates, где уместно.

------------------------------------------------------------------------

# 32. Performance

GUI не должен загружать оригинальные изображения полного размера без
необходимости.

Для списка media можно генерировать thumbnails.

Inspector загружает full normalized asset только при выборе.

Большой `source.html` и Markdown не нужно постоянно пересылать через
SSE.

Progress events должны содержать только состояние.

------------------------------------------------------------------------

# 33. Logging

Web server logging отделить от pipeline logging.

Уровни:

``` text
INFO
WARNING
ERROR
DEBUG
```

UI по умолчанию показывает:

-   user-relevant INFO;
-   warnings;
-   errors.

DEBUG доступен через technical log.

------------------------------------------------------------------------

# 34. Tests

Добавить:

``` text
tests/web/
```

Минимально протестировать:

## API

-   create job;
-   invalid URL;
-   get job;
-   cancel job;
-   completed job;
-   failed job;
-   path traversal protection.

## Application layer

-   progress events;
-   status transitions;
-   warning propagation;
-   failure propagation;
-   cancellation.

## UI

-   main page renders;
-   job page renders;
-   workspace renders;
-   document preview available;
-   inspector metadata available.

Не запускать настоящую VLM во всех UI tests.

Использовать dependency injection существующего Vision interface для
test double.

Но integration test должен хотя бы один раз пройти реальный Core без
Vision.

------------------------------------------------------------------------

# 35. End-to-end test

Добавить E2E scenario:

``` text
start local server
↓
submit local fixture URL
↓
job starts
↓
progress events emitted
↓
job completes
↓
document.md exists
↓
document.pdf exists
↓
workspace displays result
↓
image inspector displays provenance
```

Использовать локальную fixture page, чтобы тест не зависел от внешнего
интернета.

------------------------------------------------------------------------

# 36. Что не входит в Phase 6

Не реализовывать автоматически:

-   cloud deployment;
-   accounts;
-   multi-user mode;
-   authentication;
-   permissions;
-   collaborative editing;
-   cloud storage;
-   remote job workers;
-   Kubernetes;
-   Celery;
-   Redis;
-   public API;
-   React/Vue/Svelte SPA;
-   mobile application;
-   full Markdown editor;
-   WYSIWYG editor;
-   automatic translation;
-   chat with document;
-   RAG;
-   semantic search.

Это отдельные возможные последующие фазы.

------------------------------------------------------------------------

# 37. Критерии готовности Phase 6

Phase 6 считается завершённой, если:

1.  `ai-scraper ui` запускает локальный интерфейс.
2.  UI доступен только через localhost по умолчанию.
3.  Можно добавить один или несколько URL.
4.  Можно выбрать основные processing options.
5.  Можно запустить processing job.
6.  HTTP request не блокируется на время pipeline.
7.  Пользователь видит progress по стадиям.
8.  Warnings отображаются отдельно от fatal errors.
9.  Можно отменить running job.
10. После завершения доступен document workspace.
11. Можно просмотреть HTML-rendered Markdown.
12. Можно просмотреть canonical Markdown.
13. Можно просмотреть source HTML.
14. Можно выбрать изображение и увидеть provenance.
15. OCR/Vision metadata отображается в Inspector.
16. AI-generated content визуально маркирован.
17. Можно открыть итоговый PDF.
18. Можно открыть Markdown.
19. Можно открыть output folder.
20. Existing CLI продолжает работать.
21. Core не зависит от FastAPI/Web UI.
22. Web UI не содержит scraping/OCR/VLM business logic.
23. Path traversal через file endpoints невозможен.
24. Базовые API/UI/application tests проходят.
25. E2E test проходит на локальной fixture page.

------------------------------------------------------------------------

# 38. Порядок реализации Phase 6

Не реализовывай всю фазу одним большим изменением.

## Phase 6.1 --- Application boundary

Сначала:

-   проанализируй существующий Core;
-   создай/уточни `ApplicationService`;
-   переведи запуск pipeline через application layer;
-   добавь job model;
-   добавь progress events;
-   убедись, что CLI не сломан.

Контрольная точка:

``` text
CLI
 ↓
ApplicationService
 ↓
Core
```

------------------------------------------------------------------------

## Phase 6.2 --- Local API

Добавь:

``` text
FastAPI
```

Реализуй:

-   create job;
-   job status;
-   SSE progress;
-   cancellation;
-   result access.

Контрольная точка:

``` text
HTTP
 ↓
FastAPI
 ↓
ApplicationService
 ↓
Core
```

Проверить API tests до начала UI.

------------------------------------------------------------------------

## Phase 6.3 --- Basic UI

Добавь:

-   main screen;
-   URL input;
-   multiple URL list;
-   options;
-   Start;
-   progress screen;
-   warnings/errors.

На этом этапе достаточно минимального CSS.

------------------------------------------------------------------------

## Phase 6.4 --- Document workspace

Добавь:

``` text
Content
Preview
Markdown
Source
Inspector
```

Подключи реальные output artifacts.

------------------------------------------------------------------------

## Phase 6.5 --- Provenance Inspector

Добавь полноценное отображение:

-   original media;
-   normalized media;
-   OCR;
-   Vision;
-   uncertainties;
-   metadata.

------------------------------------------------------------------------

## Phase 6.6 --- History and polish

После основной функциональности:

-   recent jobs;
-   settings;
-   dependency status;
-   thumbnails;
-   UX polish;
-   accessibility;
-   graceful shutdown.

------------------------------------------------------------------------

# 39. Первая задача Cursor для Phase 6

Перед реализацией:

1.  Проанализируй текущую реализацию после Phase 1--5.
2.  Найди существующие точки входа pipeline.
3.  Определи, какие функции сейчас вызываются CLI напрямую.
4.  Предложи минимальный `ApplicationService`, не переписывая Core.
5.  Определи event model для progress reporting.
6.  Определи job lifecycle.
7.  Покажи изменения структуры проекта.
8.  Укажи новые dependencies.
9.  Укажи риски для async/thread/process execution.
10. Только после согласования архитектуры начинай Phase 6.1.

Не начинай с HTML/CSS.

Не начинай с FastAPI routes.

Сначала должна появиться корректная архитектурная граница:

``` text
UI / CLI
    ↓
ApplicationService
    ↓
Core
```

После завершения Phase 6.1 остановись и покажи:

-   созданные/изменённые файлы;
-   интерфейс `ApplicationService`;
-   job model;
-   progress event model;
-   как теперь CLI вызывает Core;
-   результаты тестов;
-   известные ограничения.

Не переходи автоматически к Phase 6.2.
