#!/usr/bin/env python3
"""Continue Phase 6 GUI manual testing from the last saved step."""

from __future__ import annotations

import json
import socket
import subprocess
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
STATE_PATH = ROOT / "scripts" / "gui_test_state.json"
DEFAULT_URL = "http://127.0.0.1:8765"
HOST = "127.0.0.1"
PORT = 8765

STEPS = [
    {
        "id": 1,
        "title": "Запуск сервера",
        "action": "Скрипт поднимает GUI. Если сервер уже запущен, этот шаг можно отметить выполненным.",
        "expect": "В логе есть Local UI и адрес http://127.0.0.1:… Процесс не падает.",
    },
    {
        "id": 2,
        "title": "Проверить адрес",
        "action": "Посмотрите URL выше. Он должен содержать 127.0.0.1, не 0.0.0.0.",
        "expect": "Только localhost. В конце лога: Press Ctrl+C to stop — сервер мы не трогаем, пока идут тесты.",
    },
    {
        "id": 3,
        "title": "Открыть GUI",
        "action": "Откройте напечатанный URL в браузере.",
        "expect": "Learning Scraper, New import, Settings, слева Projects.",
    },
    {
        "id": 4,
        "title": "Главный экран",
        "action": "Осмотрите New import.",
        "expect": "Поле URL, + Add URL, Import URL list, вставка списка, каталог вывода, имя проекта, Browser/OCR/Diagram AI/Language, Start.",
    },
    {
        "id": 5,
        "title": "Несколько URL и порядок",
        "action": "Добавьте 3 URL через + Add URL. Стрелками поменяйте порядок, крестиком удалите один.",
        "expect": "Остались 2 URL в том порядке, который вы выставили.",
    },
    {
        "id": 6,
        "title": "Импорт файла",
        "action": "Import URL list: загрузите .txt с несколькими https://… (по одному в строке). Можно взять urls.txt.",
        "expect": "Строки появились в списке URL.",
    },
    {
        "id": 7,
        "title": "Невалидный URL",
        "action": "Вставьте file:///tmp/x.html или ftp://example.com и нажмите Start.",
        "expect": "Ошибка формы. Job не создаётся, экран Process не открывается.",
    },
    {
        "id": 8,
        "title": "Запуск и прогресс",
        "action": "Вставьте обычный https://… урок и нажмите Start.",
        "expect": "Сразу Process: статус, стадии FETCH…PDF, полоса прогресса. Страница не висит до конца pipeline.",
    },
    {
        "id": 9,
        "title": "Отмена",
        "action": "На ещё идущем job нажмите Cancel.",
        "expect": "Статус CANCELLED. Результат не открывается как готовый документ.",
    },
    {
        "id": 10,
        "title": "Успешное завершение",
        "action": "Дождитесь конца другого (не отменённого) job.",
        "expect": "Workspace: Content | Document | Inspector и Processing completed (или with warnings).",
    },
    {
        "id": 11,
        "title": "Вкладки документа",
        "action": "Переключите Preview, Markdown, Source.",
        "expect": "Preview читается как урок. Markdown = document.md. Source = HTML без выполнения скриптов страницы. AI-описание в кремовом блоке.",
    },
    {
        "id": 12,
        "title": "Inspector",
        "action": "Выберите страницу с картинкой и файл в Media.",
        "expect": "Исходный URL, нормализованный файл, размеры, OCR и/или Vision, uncertainties если есть.",
    },
    {
        "id": 13,
        "title": "Открытие файлов",
        "action": "Open PDF, Open Markdown, Open Folder. Для 2+ URL — combined PDF/Markdown, если есть index.pdf/index.md.",
        "expect": "Открываются канонические файлы pipeline, не копии внутри GUI.",
    },
    {
        "id": 14,
        "title": "Settings",
        "action": "Откройте Settings. Сохраните defaults, нажмите Clear cache.",
        "expect": "Playwright/PaddleOCR/Qwen/WeasyPrint со статусом. История jobs не исчезает.",
    },
    {
        "id": 15,
        "title": "История и CLI",
        "action": "В сайдбаре откройте прошлый завершённый job. В другом терминале: uv run ai-scraper scrape --help",
        "expect": "Снова workspace. В CLI видны команды scrape и ui.",
    },
]


def load_state() -> dict:
    if STATE_PATH.is_file():
        return json.loads(STATE_PATH.read_text(encoding="utf-8"))
    return {
        "total": len(STEPS),
        "completed": 0,
        "current_step": 1,
        "percent": 0,
        "ui_url": DEFAULT_URL,
        "ui_pid": None,
    }


def save_state(state: dict) -> None:
    state["updated_at"] = datetime.now(timezone.utc).astimezone().isoformat(timespec="seconds")
    state["percent"] = round(100 * state["completed"] / state["total"])
    STATE_PATH.parent.mkdir(parents=True, exist_ok=True)
    STATE_PATH.write_text(json.dumps(state, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def port_open(host: str = HOST, port: int = PORT) -> bool:
    with socket.socket() as sock:
        sock.settimeout(0.4)
        return sock.connect_ex((host, port)) == 0


def ensure_ui(state: dict) -> str:
    if port_open():
        url = DEFAULT_URL
        state["ui_url"] = url
        return url
    log_path = ROOT / "scripts" / "gui_test_ui.log"
    process = subprocess.Popen(
        ["uv", "run", "ai-scraper", "ui", "--no-open", "--port", str(PORT)],
        cwd=ROOT,
        stdout=log_path.open("w", encoding="utf-8"),
        stderr=subprocess.STDOUT,
        start_new_session=True,
    )
    state["ui_pid"] = process.pid
    deadline = time.time() + 20
    while time.time() < deadline:
        if port_open():
            break
        if process.poll() is not None:
            raise SystemExit(f"Не удалось запустить UI. Смотрите {log_path}")
        time.sleep(0.2)
    else:
        raise SystemExit(f"UI не открыл порт {PORT}. Смотрите {log_path}")
    url = DEFAULT_URL
    state["ui_url"] = url
    return url


def stop_ui(state: dict) -> None:
    pid = state.get("ui_pid")
    if pid:
        subprocess.run(["kill", str(pid)], check=False)
    subprocess.run(["pkill", "-f", "ai-scraper ui"], check=False)
    state["ui_pid"] = None
    save_state(state)


def print_progress(state: dict) -> None:
    total = state["total"]
    done = state["completed"]
    percent = round(100 * done / total)
    print(f"\nПрогресс: {done} из {total} — {percent}%")
    bar_len = 20
    filled = round(bar_len * done / total)
    print("[" + "█" * filled + "░" * (bar_len - filled) + "]")


def print_step(step: dict) -> None:
    print(f"\nШаг {step['id']} из {len(STEPS)} — {step['title']}")
    print(f"Сделать: {step['action']}")
    print(f"Ожидание: {step['expect']}")
    print("\nДальше: напишите готово  |  ошибка  |  выход")
    print("Следующий шаг не показывается, пока этот не отмечен.")


def main() -> None:
    if "--stop" in sys.argv:
        state = load_state()
        stop_ui(state)
        print("UI остановлен. Состояние тестов сохранено.")
        return

    state = load_state()
    state["total"] = len(STEPS)
    if state.get("completed", 0) >= len(STEPS):
        print_progress(state)
        print("Все 15 шагов уже отмечены выполненными.")
        return

    url = ensure_ui(state)
    save_state(state)
    print("Продолжение ручного тестирования GUI (Phase 6).")
    print(f"Адрес: {url}")
    print_progress(state)

    current = max(1, min(state.get("current_step", 1), len(STEPS)))
    while current <= len(STEPS):
        print_step(STEPS[current - 1])
        try:
            answer = input("> ").strip().lower()
        except (EOFError, KeyboardInterrupt):
            print("\nПауза. Состояние сохранено. Завтра та же команда.")
            state["current_step"] = current
            save_state(state)
            return
        if answer in {"выход", "quit", "exit", "q"}:
            state["current_step"] = current
            state["status"] = "paused"
            save_state(state)
            print("Пауза. Состояние сохранено.")
            return
        if answer in {"ошибка", "fail", "нет"}:
            note = input("Коротко что пошло не так: ").strip()
            state["status"] = "blocked"
            state["last_error"] = {"step": current, "note": note}
            state["current_step"] = current
            save_state(state)
            print("Шаг не засчитан. Состояние сохранено, следующий шаг не открыт.")
            return
        if answer in {"готово", "done", "да", "ok", "y"}:
            state["completed"] = current
            state["current_step"] = current + 1
            state["status"] = "in_progress" if current < len(STEPS) else "completed"
            state.pop("last_error", None)
            save_state(state)
            print_progress(state)
            if current == len(STEPS):
                print("Все 15 шагов отмечены. Тестирование GUI завершено.")
                return
            current += 1
            continue
        print("Напишите: готово  или  ошибка  или  выход")


if __name__ == "__main__":
    main()
