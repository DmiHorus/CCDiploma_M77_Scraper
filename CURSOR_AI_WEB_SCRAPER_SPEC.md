# Prompt-спецификация для Cursor: AI Web Learning Scraper

## 1. Роль и цель

Ты --- senior Python engineer и AI-архитектор. Необходимо спроектировать
и реализовать локальный ИИ-ассистент для извлечения образовательных
материалов с веб-страниц, очистки контента, обработки изображений/схем и
сохранения результата одновременно в Markdown и PDF.

Система предназначена **для персонального использования и небольших
объёмов**: эпизодические запуски, обычно от одной до нескольких десятков
страниц. Поэтому приоритет --- качество и прозрачность обработки, а не
горизонтальное масштабирование.

Основные требования:

1.  Максимально точно сохранять смысл и структуру оригинального
    материала.
2.  Не использовать LLM для переписывания исходного текста без
    необходимости.
3.  Поддерживать многоязычный контент.
4.  Корректно сохранять изображения, схемы, таблицы, ссылки, код и
    математические формулы.
5.  Использовать AI/VLM только там, где детерминированного извлечения
    недостаточно.
6.  Работать преимущественно локально.
7.  Использовать только бесплатные/open-source инструменты.
8.  На выходе создавать одновременно `.md` и `.pdf`.
9.  Сохранять provenance: должно быть понятно, что получено из
    оригинала, а что сгенерировано AI.
10. Архитектура должна оставаться простой: без Celery, Redis,
    PostgreSQL, MinIO/S3, LangChain или LangGraph. FastAPI допускается
    **только** как localhost transport для локального Web UI (Phase 6),
    без публичного multi-user API.

------------------------------------------------------------------------

## 2. Основной архитектурный принцип

Использовать архитектуру:

``` text
Acquisition → Normalization → Rendering
```

AI не должен быть центральным обработчиком документа.

Каноническим представлением результата является **Markdown + локальные
assets + metadata.json**.

``` text
URL
 │
 ▼
Acquisition
 │
 ├── HTTP fetch
 └── Browser fallback
 │
 ▼
HTML
 │
 ▼
Extraction / Cleaning
 │
 ├── text
 ├── structure
 ├── links
 ├── tables
 ├── code
 ├── formulas
 └── media
 │
 ▼
Normalization
 │
 ├── Markdown
 ├── PNG assets
 ├── OCR
 └── optional VLM analysis
 │
 ▼
Canonical document
 │
 ├── document.md
 ├── metadata.json
 ├── source.html
 └── assets/*.png
 │
 ▼
Rendering
 │
 └── HTML + CSS → PDF
 │
 ▼
document.pdf
```

Главный принцип:

> Если информацию можно надёжно извлечь из HTML/DOM без AI, AI
> использовать нельзя.

------------------------------------------------------------------------

## 3. Технологический стек

Используй Python 3.12+.

Предпочтительный стек:

  -----------------------------------------------------------------------
  Задача                              Инструмент
  ----------------------------------- -----------------------------------
  HTTP                                `httpx`

  Browser rendering                   `Playwright`

  Web extraction                      `Crawl4AI`

  Fallback extraction                 `trafilatura`

  DOM utilities                       `lxml` / `BeautifulSoup4`

  Images                              `Pillow`

  OCR                                 `PaddleOCR`

  Vision Language Model               `Qwen2.5-VL-7B-Instruct`

  Lightweight VLM mode                `Qwen2.5-VL-3B-Instruct`

  Local inference                     предпочтительно `llama.cpp`;
                                      допускается другой полностью
                                      локальный backend

  Markdown                            canonical storage format

  Markdown → HTML                     `markdown-it-py` или аналог

  PDF                                 `WeasyPrint`

  Config                              YAML или TOML

  CLI                                 `Typer`

  Local Web UI                        FastAPI + Jinja2 + vanilla JS
                                      (только `127.0.0.1`)

  Data validation                     `Pydantic`

  Logging                             стандартный `logging` или
                                      `structlog`

  Tests                               `pytest`
  -----------------------------------------------------------------------

Не добавляй инфраструктурные зависимости без необходимости.

------------------------------------------------------------------------

# 4. Функциональные требования

## 4.1 CLI

Первая версия должна быть CLI-приложением.

Пример:

``` bash
ai-scraper scrape "https://example.com/course/lesson-1"
```

Дополнительные параметры:

``` bash
ai-scraper scrape URL \
    --output ./output \
    --browser auto \
    --ocr auto \
    --vision auto \
    --language auto
```

Поддержать режим обработки нескольких URL:

``` bash
ai-scraper scrape \
    URL1 \
    URL2 \
    URL3 \
    --output ./course
```

Также предусмотреть:

``` bash
ai-scraper scrape --file urls.txt
```

Локальный Web UI (Phase 6):

``` bash
ai-scraper ui
ai-scraper ui --port 8765
```

CLI и UI вызывают один и тот же `ApplicationService`. Core не зависит от
FastAPI. UI не содержит scraping/OCR/VLM-логики.

------------------------------------------------------------------------

# 5. Этап 1 --- Acquisition

Создай компонент:

``` text
src/acquisition/
```

с ответственностью только за получение страницы.

## 5.1 HTTP-first strategy

Сначала пробовать обычный HTTP request через `httpx`.

Алгоритм:

``` text
URL
 ↓
httpx
 ↓
HTML validation
 ↓
достаточно контента?
 ├── YES → вернуть HTML
 └── NO  → Playwright
```

Нельзя запускать браузер для каждой страницы без необходимости.

## 5.2 Определение необходимости browser rendering

Создать эвристику `requires_browser()`.

Учитывать:

-   практически пустой `<body>`;
-   большое количество JS при малом количестве текста;
-   наличие SPA root (`#app`, `#root`) без контента;
-   отсутствие ожидаемого article/main content;
-   страницы, где HTTP-версия существенно отличается от rendered DOM.

При fallback использовать Playwright.

Поддержать:

-   JavaScript;
-   lazy loading;
-   scrolling;
-   cookies;
-   session state;
-   авторизованные страницы через сохранённую browser session.

## 5.3 Сохранение оригинала

После успешного получения страницы обязательно сохранить:

``` text
source.html
```

Не изменять этот файл.

Он является исходным артефактом для debugging и повторной обработки.

------------------------------------------------------------------------

# 6. Этап 2 --- Extraction

Создать:

``` text
src/extraction/
```

Основной extractor:

``` text
Crawl4AI
```

Fallback:

``` text
Trafilatura
```

`BeautifulSoup4/lxml` использовать для специализированной DOM-обработки.

Из HTML необходимо извлекать:

-   title;
-   headings H1-H6;
-   paragraphs;
-   ordered/unordered lists;
-   blockquotes;
-   links;
-   images;
-   figure/figcaption;
-   tables;
-   code/pre;
-   metadata;
-   MathJax/KaTeX;
-   embedded media metadata.

Видео и аудио **не входят** в канонический Markdown и PDF:

-   теги `iframe` / `video` / `audio` (плееры GetCourse, YouTube, Vimeo
    и т.п.);
-   прямые ссылки на файлы (`.mp4`, `.webm`, `.mp3` и аналоги).

Их provenance сохранять только в `metadata.json` в поле `embeds`.
В `document.md` и `document.pdf` не вставлять плейсхолдеры вида
`[Встроенный медиафайл](url)` и не показывать URL плеера.

------------------------------------------------------------------------

# 7. Принцип semantic fidelity

Основной текст нельзя отправлять LLM с инструкцией:

``` text
rewrite
improve
make readable
structure
summarize
```

по умолчанию.

Структура Markdown должна максимально детерминированно восстанавливаться
из DOM:

``` text
<h1> → #
<h2> → ##
<h3> → ###
<p> → paragraph
<ul> → list
<ol> → numbered list
<blockquote> → >
<pre><code> → fenced code
```

Сохранять порядок элементов оригинального документа.

Не менять:

-   факты;
-   терминологию;
-   числовые значения;
-   названия;
-   примеры;
-   предупреждения;
-   оговорки;
-   ссылки.

Если extraction не уверен в элементе, лучше сохранить его с минимальным
преобразованием, чем реконструировать через LLM.

------------------------------------------------------------------------

# 8. Очистка контента

Удалять:

-   navigation;
-   cookie banners;
-   headers;
-   footers;
-   sidebars;
-   advertising;
-   social widgets;
-   duplicated navigation;
-   unrelated recommendations;
-   video/audio players and file links (keep metadata only);
-   LMS-обращения к студенту («Дорогой студент!…»);
-   блоки «Что мы умеем», «Эксперт модуля», «На следующем занятии»;
-   виджет сдачи «Задание» и блок «Ответы и комментарии»
    (формулировку **«Домашнее задание»** сохранять).

Но соблюдать conservative cleaning.

Если классификация блока неоднозначна --- сохранить его.

Не удалять автоматически:

-   callouts;
-   notes;
-   warnings;
-   examples;
-   exercises;
-   definitions;
-   captions;
-   references;
-   footnotes.

------------------------------------------------------------------------

# 9. Математика

Для MathJax/KaTeX не использовать OCR или VLM, если LaTeX доступен в
DOM.

Искать:

-   MathJax nodes;
-   `script[type="math/tex"]`;
-   KaTeX annotations;
-   `data-latex`;
-   MathML;
-   accessibility representations.

Приоритет:

``` text
LaTeX source
    ↓
MathML
    ↓
DOM text
    ↓
OCR/VLM fallback
```

В Markdown сохранять формулы как:

``` markdown
$E = mc^2$
```

или:

``` markdown
$$
E = mc^2
$$
```

------------------------------------------------------------------------

# 10. Media pipeline

Создать:

``` text
src/media/
```

## 10.1 Загрузка

Для каждого изображения сохранить:

-   source URL;
-   original filename;
-   MIME type;
-   dimensions;
-   original alt;
-   original caption;
-   local filename;
-   SHA-256.

Избегать повторного скачивания одинаковых изображений.

Использовать content hash для дедупликации.

------------------------------------------------------------------------

# 11. Единый формат изображений

Canonical media format:

``` text
PNG
```

Все raster images нормализовать в PNG.

Для:

-   JPEG;
-   WebP;
-   AVIF;
-   GIF static frames;
-   browser screenshots;

создавать нормализованный PNG.

Рекомендуемая максимальная длинная сторона:

``` text
3000 px
```

Не увеличивать маленькие изображения без необходимости.

Не применять lossy compression.

## SVG

Если исходник SVG:

``` text
original.svg
normalized.png
```

Сохранять оба файла.

Markdown/PDF pipeline по умолчанию использует PNG.

------------------------------------------------------------------------

# 12. Классификация изображений

До вызова VLM классифицировать изображение.

Минимальные классы:

``` text
PHOTO
ILLUSTRATION
SCREENSHOT
DIAGRAM
CHART
EQUATION
DECORATIVE
UNKNOWN
```

Использовать:

-   DOM context;
-   alt/caption;
-   dimensions;
-   filename;
-   OCR text;
-   простые эвристики.

Не отправлять каждое изображение в VLM.

------------------------------------------------------------------------

# 13. OCR

Использовать PaddleOCR.

OCR должен поддерживать multilingual content.

Режим:

``` text
ocr = auto
```

Запускать OCR преимущественно для:

-   screenshots;
-   diagrams;
-   charts;
-   изображений с заметным текстовым содержимым.

Результат OCR хранить отдельно в metadata.

Не заменять изображение OCR-текстом.

------------------------------------------------------------------------

# 14. Vision Language Model

Основная модель:

``` text
Qwen2.5-VL-7B-Instruct
```

Lightweight option:

``` text
Qwen2.5-VL-3B-Instruct
```

VLM использовать только для изображений, где требуется **семантическое
понимание**:

-   architecture diagrams;
-   process diagrams;
-   flowcharts;
-   scientific diagrams;
-   charts;
-   complex screenshots.

Pipeline:

``` text
image
  ↓
PaddleOCR
  ↓
OCR text + bounding information
  ↓
VLM
    input:
      image
      OCR
      alt
      caption
      surrounding text
  ↓
semantic description
```

------------------------------------------------------------------------

# 15. VLM prompt

Использовать строгий prompt примерно следующего содержания:

``` text
You are analyzing an image extracted from educational material.

Your task is to describe only information that is visibly supported by
the image and supplied context.

Inputs:
- image
- OCR text
- original alt text
- original caption
- surrounding document text

For diagrams:
1. Identify the type of diagram.
2. Identify visible components.
3. Describe explicitly visible relationships and direction of connections.
4. Preserve terminology from the image.
5. Preserve numerical values exactly.
6. Do not infer relationships that are not visually supported.
7. If text is unreadable or ambiguous, explicitly mark it as uncertain.
8. Do not replace the image with your description.

For charts:
1. Identify axes and units.
2. Identify series/categories.
3. Report visible trends.
4. Preserve values exactly where readable.
5. Do not extrapolate beyond the displayed data.

Return JSON:

{
  "type": "...",
  "description": "...",
  "visible_text": [],
  "relationships": [],
  "uncertainties": []
}
```

Описание VLM является дополнительным metadata/enrichment и не заменяет
оригинал.

------------------------------------------------------------------------

# 16. Markdown representation

Canonical output:

``` text
document.md
```

Пример изображения:

``` markdown
![Original caption](assets/diagram_003.png)

> **Описание схемы:** Компонент A передаёт данные компоненту B...
>
> *Описание автоматически сформировано по изображению.*
```

Если AI description отсутствует:

``` markdown
![Original caption](assets/image_001.png)
```

Не создавать AI caption, если исходная подпись уже достаточна и
изображение не требует интерпретации.

------------------------------------------------------------------------

# 17. Provenance

Это обязательное требование.

Для каждого существенного элемента должно быть возможно определить
происхождение.

Создать:

``` text
metadata.json
```

Пример:

``` json
{
  "source_url": "https://example.com",
  "title": "Lesson 1",
  "language": "de",
  "retrieved_at": "ISO-8601",
  "fetch_method": "httpx",
  "extractor": "crawl4ai",
  "images": [
    {
      "file": "assets/diagram_003.png",
      "source_url": "https://example.com/diagram.png",
      "sha256": "...",
      "original_alt": "...",
      "original_caption": "...",
      "ocr": {
        "engine": "paddleocr",
        "text": "..."
      },
      "ai": {
        "model": "Qwen2.5-VL-7B-Instruct",
        "description": "...",
        "uncertainties": []
      }
    }
  ]
}
```

AI-generated content всегда маркировать отдельно.

------------------------------------------------------------------------

# 18. Multilingual support

Не переводить контент автоматически.

Определять язык документа и сохранять оригинальный язык.

Поддерживать документы, содержащие несколько языков одновременно.

Требования:

-   Unicode end-to-end;
-   UTF-8;
-   multilingual OCR;
-   Unicode-compatible fonts для PDF;
-   отсутствие предположения, что язык документа --- английский;
-   сохранение оригинальных символов;
-   корректная работа с кириллицей, латиницей и другими письменностями.

Добавить возможность:

``` bash
--language auto
```

и ручного override:

``` bash
--language ru
--language en
--language de
```

Этот параметр может влиять на OCR, но не должен приводить к переводу
текста.

------------------------------------------------------------------------

# 19. PDF generation

Canonical source для PDF:

``` text
document.md
```

Pipeline:

``` text
document.md
    ↓
Markdown renderer
    ↓
HTML
    ↓
CSS
    ↓
WeasyPrint
    ↓
document.pdf
```

Не создавать PDF независимо от Markdown.

Это гарантирует соответствие двух выходных форматов.

------------------------------------------------------------------------

# 20. CSS template

Создать:

``` text
templates/default.css
```

CSS должен обеспечивать:

-   A4;
-   читаемые поля;
-   Unicode fonts;
-   H1-H4 hierarchy;
-   code blocks;
-   tables;
-   blockquotes;
-   captions;
-   responsive image sizing;
-   page numbers;
-   controlled page breaks.

Для изображений:

``` css
img {
    max-width: 100%;
    height: auto;
}

figure,
table,
pre {
    break-inside: avoid;
}
```

Не встраивать шрифты, требующие платной лицензии.

------------------------------------------------------------------------

# 21. Output structure

Одна страница:

``` text
output/
└── lesson-01/
    ├── document.md
    ├── document.pdf
    ├── source.html
    ├── metadata.json
    └── assets/
        ├── image_001.png
        ├── diagram_002.png
        ├── diagram_002.original.svg
        └── image_003.png
```

Несколько страниц курса:

``` text
course/
├── index.md
├── index.pdf
├── lesson-01/
├── lesson-02/
└── lesson-03/
```

Не терять исходный порядок URL.

------------------------------------------------------------------------

# 22. Архитектура Python-проекта

Предлагаемая структура:

``` text
ai-web-scraper/
├── pyproject.toml
├── README.md
├── config.example.yaml
├── src/
│   └── ai_web_scraper/
│       ├── __init__.py
│       ├── cli.py
│       ├── config.py
│       ├── models.py
│       │
│       ├── acquisition/
│       │   ├── __init__.py
│       │   ├── fetcher.py
│       │   ├── http.py
│       │   └── browser.py
│       │
│       ├── extraction/
│       │   ├── __init__.py
│       │   ├── extractor.py
│       │   ├── crawl4ai.py
│       │   ├── trafilatura.py
│       │   ├── dom.py
│       │   └── math.py
│       │
│       ├── media/
│       │   ├── __init__.py
│       │   ├── downloader.py
│       │   ├── normalizer.py
│       │   ├── classifier.py
│       │   └── dedup.py
│       │
│       ├── ocr/
│       │   ├── __init__.py
│       │   └── paddle.py
│       │
│       ├── vision/
│       │   ├── __init__.py
│       │   ├── base.py
│       │   ├── qwen.py
│       │   └── prompts.py
│       │
│       ├── document/
│       │   ├── __init__.py
│       │   ├── builder.py
│       │   ├── markdown.py
│       │   └── metadata.py
│       │
│       └── rendering/
│           ├── __init__.py
│           ├── html.py
│           └── pdf.py
│
├── templates/
│   └── default.css
│
└── tests/
    ├── fixtures/
    ├── test_acquisition.py
    ├── test_extraction.py
    ├── test_media.py
    └── test_rendering.py
```

Не создавать абстракции ради абстракций. Если модуль в первой реализации
состоит из нескольких строк и не имеет самостоятельной ответственности,
допустимо объединить его с соседним.

------------------------------------------------------------------------

# 23. Internal document model

Не передавать между этапами произвольные dictionaries.

Создать Pydantic models.

Например:

``` python
class Document:
    source_url: str
    title: str | None
    language: str | None
    blocks: list[ContentBlock]
    media: list[MediaAsset]
    metadata: dict
```

Типы `ContentBlock`:

``` text
Heading
Paragraph
ListBlock
Quote
CodeBlock
Table
Formula
ImageReference
```

`MediaAsset` должен хранить provenance и результаты OCR/VLM.

Markdown генерируется из этой модели.

Это позволяет не связывать extraction напрямую с rendering.

------------------------------------------------------------------------

# 24. Error handling

Pipeline не должен полностью падать из-за ошибки второстепенного
компонента.

Примеры:

``` text
VLM failed
→ сохранить изображение без AI description

OCR failed
→ сохранить изображение

PDF failed
→ сохранить Markdown + assets

Trafilatura failed
→ использовать результат Crawl4AI

HTTP failed
→ попробовать Playwright
```

Но если невозможно получить основной контент страницы:

``` text
FAILED
```

и явно вывести причину.

Не создавать пустой или выдуманный документ.

------------------------------------------------------------------------

# 25. Logging

Для каждого URL логировать:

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

Пример:

``` text
[FETCH] httpx succeeded
[EXTRACT] Crawl4AI: 8,421 chars
[MEDIA] 7 images found
[MEDIA] 2 duplicate images skipped
[OCR] 3 images processed
[VISION] 2 diagrams analyzed
[BUILD] Markdown created
[PDF] PDF created
[DONE] ./output/lesson-01/
```

Ошибки должны содержать понятное описание и URL/asset, к которому они
относятся.

------------------------------------------------------------------------

# 26. Cache

Поскольку инструмент используется эпизодически, не добавлять Redis.

Использовать filesystem cache:

``` text
.cache/
├── pages/
├── images/
├── ocr/
└── vision/
```

Cache key:

``` text
SHA256(input + relevant configuration + model/version)
```

Повторный запуск не должен повторно:

-   скачивать неизменившиеся изображения;
-   запускать OCR;
-   запускать VLM;

если входные данные не изменились.

------------------------------------------------------------------------

# 27. Configuration

Пример:

``` yaml
fetch:
  browser: auto
  timeout: 30
  save_html: true

extraction:
  primary: crawl4ai
  fallback: trafilatura
  conservative_cleaning: true

media:
  format: png
  max_dimension: 3000
  preserve_svg: true
  deduplicate: true

ocr:
  enabled: auto
  engine: paddleocr
  language: auto

vision:
  enabled: auto
  backend: local
  model: qwen2.5-vl-7b
  model_path: null
  mmproj_path: null
  analyze:
    - diagram
    - chart
    - complex_screenshot

output:
  markdown: true
  pdf: true
  save_metadata: true
  save_source_html: true
```

------------------------------------------------------------------------

# 28. Quality control

Реализовать простые автоматические проверки результата.

Проверять:

### Content

-   document is not empty;
-   title preserved where available;
-   heading order is valid;
-   suspiciously large content loss;
-   links preserved;
-   code blocks preserved.

### Media

-   referenced files exist;
-   images can be decoded;
-   no broken Markdown paths;
-   image dimensions are valid.

### PDF

-   PDF generated;
-   PDF file is not empty.

### Semantic preservation

Сравнивать объём extracted text с исходным content candidate.

Если после cleaning удалено подозрительно много текста, например более
заданного threshold, выводить warning:

``` text
WARNING: extraction removed 63% of candidate textual content.
Review source.html and document.md.
```

Не пытаться автоматически "восстановить" потерянный текст через LLM.

------------------------------------------------------------------------

# 29. Tests

Создать fixture pages минимум для следующих сценариев:

1.  обычная статическая статья;
2.  JS-rendered page;
3.  страница с navigation/sidebar;
4.  MathJax;
5.  KaTeX;
6.  code blocks;
7.  tables;
8.  PNG/JPEG/WebP;
9.  SVG diagram;
10. diagram with text;
11. multilingual page;
12. page with mixed languages;
13. duplicated image;
14. missing/broken image;
15. page where primary extractor fails.

Тестировать не только отсутствие exceptions, но и preservation важных
элементов.

------------------------------------------------------------------------

# 30. MVP scope

Первая рабочая версия должна реализовывать:

``` text
URL
 ↓
httpx / Playwright
 ↓
content extraction
 ↓
Markdown
 ↓
image download + PNG normalization
 ↓
metadata.json
 ↓
HTML
 ↓
WeasyPrint
 ↓
PDF
```

После стабильной работы добавить:

``` text
PaddleOCR
```

После этого:

``` text
Qwen2.5-VL
```

Не начинать реализацию с VLM.

------------------------------------------------------------------------

# 31. Порядок разработки

Работай итеративно.

## Phase 1 --- Core

Реализуй:

-   project skeleton;
-   configuration;
-   CLI;
-   HTTP acquisition;
-   Playwright fallback;
-   source.html;
-   extraction;
-   internal document model;
-   Markdown;
-   images;
-   PDF.

После Phase 1 инструмент должен уже быть полезен без AI.

## Phase 2 --- Extraction quality

Добавь:

-   Trafilatura fallback;
-   special DOM handlers;
-   MathJax/KaTeX;
-   tables;
-   code;
-   conservative cleaning;
-   omit video/audio URLs from Markdown and PDF;
-   drop LMS student address, skill recap, expert bio, next-lesson teaser,
    assignment widget and comments; keep homework;
-   extraction quality checks.

## Phase 3 --- Media intelligence

Добавь:

-   image classification;
-   PaddleOCR;
-   SVG handling;
-   OCR metadata.

## Phase 4 --- Vision

Добавь:

-   local Qwen2.5-VL;
-   diagram/chart analysis;
-   VLM cache;
-   uncertainty reporting.

## Phase 5 --- Multi-page documents

Добавь:

-   list of URLs;
-   course-level index;
-   объединённый Markdown;
-   объединённый PDF;
-   сохранение порядка страниц.

## Phase 6 --- Local Web UI

Добавь локальный GUI поверх уже стабильного Core (Phase 1--5).

Целевая цепочка:

``` text
Browser → FastAPI (127.0.0.1) → ApplicationService → Core
```

CLI остаётся независимым и тоже идёт через `ApplicationService`.

### Границы

-   GUI/HTTP-слой не импортирует `acquisition`, `extraction`, OCR, Vision,
    rendering.
-   Не дублировать pipeline в routes.
-   Не использовать React/Vue/Svelte, Celery, Redis, публичный API.
-   Один running job (in-process `ThreadPoolExecutor`, max_workers=1).
-   Сервер по умолчанию только `127.0.0.1`.
-   UI принимает только `http`/`https` URL (не `file://`, `ftp://`,
    `javascript:`, `data:`). CLI/Core по-прежнему могут брать `file://`
    для тестов.
-   File endpoints только внутри output job; path traversal запрещён.

### Job model

Статусы: `PENDING`, `RUNNING`, `COMPLETED`, `COMPLETED_WITH_WARNINGS`,
`FAILED`, `CANCELLED`. История --- SQLite (`cache/jobs.sqlite`), без
дублирования документов в БД.

Прогресс --- SSE `GET /api/jobs/{id}/events`. Стадии: FETCH, EXTRACT,
MEDIA, OCR, VISION, BUILD, PDF, DONE. Cancel --- cooperative
(`threading.Event`).

### API (локальный)

``` text
POST /api/jobs
GET  /api/jobs/{id}
GET  /api/jobs/{id}/events
POST /api/jobs/{id}/cancel
GET  /api/jobs/{id}/documents[/{document_id}]
GET  /api/jobs/{id}/assets/{asset_id}
GET  /api/jobs/{id}/files/{rel_path}
POST /api/jobs/{id}/open
GET/PUT /api/config
```

### UI

Jinja2 + небольшой vanilla JS + CSS (paper/teal tokens в
`src/ai_web_scraper/web/static/css/app.css`).

Экраны: New import (несколько URL, reorder, `.txt`, options), Process
(SSE progress, warnings, Cancel), Document workspace (Content / Preview /
Markdown / Source / Inspector), Settings (dependencies, cache).

После job: Open PDF / Markdown / Folder; для курса --- combined
index.md/pdf. Preview визуально маркирует AI descriptions. Inspector
показывает provenance изображения, OCR и Vision.

Запуск: `ai-scraper ui` выбирает свободный localhost-порт, печатает URL,
открывает браузер.

Тесты: `tests/web/` (API, application, pages, E2E на локальной fixture
без VLM). Один integration-прогон реального Core без Vision обязателен.

Подробности реализации: `CURSOR_AI_WEB_SCRAPER_PHASE_6_WEB_UI.md`.

------------------------------------------------------------------------

# 32. Что запрещено делать

Без отдельного решения пользователя не добавляй:

-   FastAPI вне localhost Web UI (Phase 6);
-   Django;
-   Flask;
-   Celery;
-   Redis;
-   PostgreSQL;
-   MongoDB;
-   S3;
-   MinIO;
-   Kubernetes;
-   Docker как обязательное условие запуска;
-   LangChain;
-   LangGraph;
-   LlamaIndex;
-   paid LLM APIs;
-   GPT-4o;
-   Claude;
-   автоматический перевод;
-   автоматическое переписывание исходного текста.

Не создавать agent architecture там, где достаточно обычного
deterministic pipeline.

------------------------------------------------------------------------

# 33. Критерии готовности

Решение считается рабочим, если команда:

``` bash
ai-scraper scrape "https://example.com/lesson"
```

создаёт:

``` text
output/lesson/
├── document.md
├── document.pdf
├── source.html
├── metadata.json
└── assets/
```

и выполняются следующие условия:

1.  Основной учебный текст сохранён без смыслового переписывания.
2.  Навигационный шум в основном удалён.
3.  Заголовки и порядок разделов сохранены.
4.  Ссылки сохранены.
5.  Изображения локализованы.
6.  Изображения доступны из Markdown.
7.  PDF содержит те же материалы, что Markdown.
8.  Формулы сохраняются, если доступны в DOM.
9.  Unicode/multilingual text корректно отображается.
10. AI-generated descriptions явно отличаются от исходного контента.
11. Ошибка OCR/VLM не уничтожает основной документ.
12. Повторный запуск использует cache.
13. Для работы базового pipeline не требуется платный API.
14. `ai-scraper ui` поднимает локальный интерфейс только на localhost.
15. HTTP request создания job не блокируется на время pipeline.
16. Path traversal через file endpoints невозможен.

------------------------------------------------------------------------

# 34. Правила работы Cursor при реализации

Перед написанием значительного объёма кода:

1.  Изучи существующую структуру repository.
2.  Не переписывай рабочие компоненты без необходимости.
3.  Сначала сформируй короткий implementation plan.
4.  Реализуй только текущую фазу.
5.  После каждого значимого изменения запускай соответствующие тесты.
6.  Не скрывай failing tests.
7.  Не заменяй отсутствующую функциональность mock-реализацией и не
    объявляй её готовой.
8.  Не добавляй зависимости без объяснимой необходимости.
9.  Проверяй актуальный API используемых библиотек по установленной
    версии.
10. Все внешние интеграции изолируй интерфейсами, чтобы OCR/VLM backend
    можно было заменить.
11. Не используй LLM как fallback для ошибок программной логики.
12. Предпочитай deterministic behavior.
13. При неоднозначности, способной привести к потере исходного контента,
    выбирай сохранение контента.

------------------------------------------------------------------------

# 35. Первая задача Cursor

Начни с **Phase 1 --- Core**.

Сначала:

1.  Проанализируй текущий repository.
2.  Предложи финальную структуру проекта с учётом уже существующих
    файлов.
3.  Определи минимальный набор dependencies.
4.  Опиши data flow от URL до `document.md` и `document.pdf`.
5.  Укажи потенциальные технические риски.
6.  Только после этого переходи к реализации.

Не реализуй PaddleOCR и Qwen2.5-VL в первой итерации.

Первая контрольная точка:

``` text
URL
→ fetch
→ clean extraction
→ internal Document
→ Markdown + local images
→ HTML
→ PDF
```

После достижения этой точки остановись, покажи:

-   созданные/изменённые файлы;
-   архитектурные решения;
-   команды установки;
-   команду запуска;
-   результаты тестов;
-   известные ограничения Phase 1.

Не переходи автоматически к Phase 2.
