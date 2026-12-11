---
name: ai-web-scraper
description: Работа с репозиторием ai-web-scraper (локальный сборщик учебных страниц в HTML/JSON/MD/PDF, CLI + веб-интерфейс на FastAPI). Используй, когда нужно разобраться в структуре проекта, запустить UI или CLI, внести изменение в Python/шаблоны/JS/CSS, обновить README, найти причину ошибки, прогнать тесты или подготовить репозиторий к публикации.
---

# ai-web-scraper

Локальный инструмент: берёт ссылки на учебные уроки и собирает HTML, JSON, Markdown и PDF с картинками (при желании OCR и описания схем моделью). Два входа: CLI `ai-scraper` и локальный веб-интерфейс `ai-scraper ui`. Пользователь общается по-русски, отвечай по-русски.

## Карта репозитория

Конвейер: **Acquisition → Extraction → Media → Document → Rendering**. Код в `src/ai_web_scraper/`:

| Каталог / файл | Что внутри |
|---|---|
| `acquisition/` | загрузка страницы (httpx, Playwright), вход на сайт (`auth.py`) |
| `extraction/` | разбор DOM, очистка, формулы, запасной trafilatura/crawl4ai, `postprocess.py` |
| `media/` | скачивание и нормализация картинок, OCR, SVG, `vision/` (VLM: engines, weights, prompt) |
| `document/` | сборка документа, Markdown, метаданные, индекс курса |
| `rendering/` | HTML и PDF (WeasyPrint), CSS — `templates/default.css` |
| `pipeline/` | `session.py` (AuthSession), `page.py` (одна страница), `batch.py` (список URL) |
| `application/` | фасад `ApplicationService` (`service.py`) над `ProjectRegistry`, `JobRunner`, `SettingsService`; журнал ошибок, события SSE, прогресс |
| `api/`, `web/` | REST-маршруты; страницы (`web/routes/pages.py`), Jinja-шаблоны, статика |
| `cli.py`, `config.py`, `log.py`, `models.py` | команды `scrape` и `ui`, конфиг (pydantic), типизированный прогресс (`Stage`, `EventKind`) |

Веб-статика: `web/static/js/` — ES-модули без сборки (`main.js` — вход; по модулю на экран: `setup`, `job`, `workspace`, `settings`, `journal`, `sidebar`; общие `util`, `notify`, `theme`). Стили: `css/app.css` (свои токены) + собранный `css/tailwind.css`; шрифты лежат локально в `static/fonts/` — интерфейс работает без интернета.

Тесты: `tests/` (конвейер, извлечение, медиа) и `tests/web/` (API, сервис, страницы, Playwright). Общие помощники — `tests/web/helpers.py` (`make_service`, `fake_scrape`, `write_lesson`).

Локальные файлы, которых нет в git и которые нельзя коммитить: `config.yaml`, `urls.txt`, `zerocoder-state.json` и `scripts/gui_test_state.json` (сессии и cookies), любые `.env*`. Не читай их содержимое без необходимости и не показывай в ответах.

## Запуск

```bash
uv sync && uv run playwright install chromium     # один раз
export DYLD_FALLBACK_LIBRARY_PATH=/opt/homebrew/lib   # macOS: нужен WeasyPrint (brew install pango)
uv run ai-scraper ui --no-open                     # http://127.0.0.1:8765 (--port, --config)
uv run ai-scraper scrape URL --output ./out        # или --file urls.txt
```

**Известная проблема этой машины.** Репозиторий лежит в папке iCloud, и `uv` создаёт `.venv/.../ai_web_scraper.pth` с флагом `hidden`; Python 3.13+ такие файлы пропускает, и `uv run ai-scraper` падает с `ModuleNotFoundError: ai_web_scraper`. Флаг возвращается при каждой синхронизации `uv`. Надёжный обход — `PYTHONPATH=src uv run ai-scraper ...`. Тесты это не затрагивает (`pythonpath` задан в `pyproject.toml`).

Сервис, запущенный тобой для проверки, останавливай по своему PID, чужие процессы не трогай.

## Внесение изменений

1. Прочитай код вокруг правки и тесты на него. Бизнес-логику держи в `application/` и `pipeline/`, а не в `web/routes`.
2. Шаблоны (`web/templates/`) и JS-модули меняй вместе: селекторы и `data-*` атрибуты используют и Playwright-тесты. Повторяющийся показ ошибок — `showError()` из `util.js`.
3. Новые Tailwind-классы в шаблонах или JS не появятся, пока не пересобран `tailwind.css`: `TAILWIND_BIN=/путь/к/tailwindcss tools/tailwind/build.sh` (standalone CLI v3.4.17, node не нужен; бинарника в репозитории нет). Класс вида `bg-[var(--x)]/85` Tailwind 3 не генерирует.
4. Состояние UI — на сервере; в браузере только черновик формы (`sessionStorage`) и настройка звука (`localStorage`). Список ссылок проекта сохраняется автоматически через `/api/projects/lock`.
5. После правки — тесты (см. ниже). Для UI-изменений тест на реальном браузере обязателен: добавь сценарий в `tests/web/test_ui_playwright.py` и убедись, что он падает без правки (временно отключи код и верни `git checkout`).
6. Не коммить и не пушь без явной просьбы пользователя. В коммитах добавляй строку `Co-Authored-By: ...`, которую задаёт окружение сессии.

## Тесты и проверка ошибок

```bash
DYLD_FALLBACK_LIBRARY_PATH=/opt/homebrew/lib uv run pytest -q              # всё (~30 с)
uv run pytest -q -m "not browser"                                          # без Chromium (~5 с)
uv run pytest -q -m browser -k <часть_имени>                               # только браузерные
.claude/skills/ai-web-scraper/scripts/preflight.sh [--quick]               # окружение, ruff F, тесты, секреты, README, публикация
```

- Браузерные тесты поднимают `uvicorn` в потоке и headless Chromium, сами пропускаются без Chromium и проверяют, что в консоли нет ошибок и нет запросов к внешним хостам.
- Были единичные нестабильные падения браузерных тестов на таймингах. Перед выводом «тест сломан» перезапусти его 2–3 раза; если падение стабильно — это дефект.
- Диагностика сбоя задачи: статус и лог задачи видны на странице `/jobs/{id}` (технический журнал); ошибки приложения и интерфейса — экран «Журнал» (`/journal`, файл `error-journal.jsonl` в каталоге кэша, `cache.directory` в конфиге, по умолчанию `.cache`). Для ошибок страницы смотри консоль браузера и `ErrorJournal`.
- Для проверки глазами сделай скрипт в scratchpad: подними сервис через `make_service(...)` и `create_app(...)`, засей задачи (`service.create_job(...)`, `write_lesson(...)`), пройди экраны Playwright и сохрани скриншоты. Так найдены переполнения вёрстки (`scrollWidth > innerWidth`) и расхождение счётчика страниц; такие проверки проходи при ширине 1280 и 390 px.

## README

`README.md` — единственная документация для пользователя. Разделы: Интерфейс, Несколько страниц, Установка, Запуск CLI, Результат, Тесты, Проверка GUI, Ограничения.

Обновляй README в том же изменении, если правка затрагивает: кнопки и поведение экранов (раздел «Интерфейс» и чек-лист «Проверка GUI»), флаги CLI или конфиг, установку и extras, структуру результата, команды тестов.

- Описывай то, что есть в коде. Перед тем как написать команду, флаг, файл или текст кнопки, проверь их (`grep`, `ai-scraper --help`, `ls`). Раньше в README оставались упоминания несуществующего: `.env.example`, кнопка «Зафиксировать ссылку».
- Шаблона `.env.example` нет и быть не может: `.env*` в `.gitignore`. Переменные входа на сайт: `AI_SCRAPER_SITE_USERNAME`, `AI_SCRAPER_SITE_PASSWORD`.
- `preflight.sh` проверяет, что файлы, упомянутые в README, существуют.

## Подготовка к публикации

Удалённый репозиторий — GitHub `DmiHorus/CCDiploma_M77_Scraper`, ветка `main`. Перед публикацией или сменой видимости:

1. `preflight.sh` без `--quick`: всё зелёное, предупреждения разобраны.
2. Секреты: в `git ls-files` нет `.env*`, `config.yaml`, `*state.json`, `urls.txt`; `git grep` по паролям и токенам пуст; в истории тоже (`git log -p -S<фрагмент>`), потому что удаление файла из последнего коммита историю не чистит.
3. Лицензия: MIT (`LICENSE`, автор Dmitry Gorbachev, поле `license` в `pyproject.toml`). Шрифты Inter и JetBrains Mono — SIL OFL, это отражено в README; при добавлении зависимостей или встроенных ресурсов проверяй совместимость их лицензий.
4. Служебные материалы (исходные ТЗ и заметки) из корня убраны; в репозитории только код, README и лицензия. Не добавляй обратно черновики, планы и ТЗ — их место вне репозитория.
5. README актуален и проходит чек-лист «Проверка GUI» на чистой установке (`uv sync`, `playwright install chromium`).
6. `pyproject.toml`: версия и описание актуальны, `uv.lock` закоммичен.
7. Публикацию, push и смену видимости репозитория делай только по явной просьбе пользователя и назови, что именно будет отправлено.
