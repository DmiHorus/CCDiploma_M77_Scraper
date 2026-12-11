from __future__ import annotations

import subprocess
import sys
from pathlib import Path

_DIALOG_TIMEOUT = 300  # seconds; a human is picking a folder, not a fast op.

_TK_SCRIPT = """
import sys
import tkinter
import tkinter.filedialog

root = tkinter.Tk()
root.withdraw()
root.attributes("-topmost", True)
path = tkinter.filedialog.askdirectory(initialdir=sys.argv[1], title=sys.argv[2])
root.destroy()
sys.stdout.write(path or "")
"""


class FolderDialogError(Exception):
    """Raised when the native folder-picker dialog could not be shown."""


class _PickerUnavailable(Exception):
    """This picker cannot run in the current environment; try the next one."""


def open_folder_dialog(initial_dir: str, *, title: str = "Выберите папку вывода") -> str | None:
    """Show a native OS folder-picker dialog and return the chosen path.

    Returns None if the user cancelled. Prefer the platform dialog (Finder on
    macOS, zenity/kdialog on Linux) and only then fall back to Tk, which is
    often missing from Homebrew/uv CPython builds.
    Raises FolderDialogError if no dialog could be launched.
    """
    start = _existing_dir(initial_dir)
    errors: list[str] = []
    for picker in (_pick_with_osascript, _pick_with_zenity, _pick_with_kdialog, _pick_with_tkinter):
        try:
            return picker(start, title)
        except _PickerUnavailable as exc:
            errors.append(str(exc))
            continue
        except (OSError, subprocess.TimeoutExpired) as exc:
            raise FolderDialogError(f"Не удалось открыть диалог выбора папки: {exc}") from exc
    detail = "; ".join(errors) if errors else "нет доступного диалога"
    raise FolderDialogError(f"Диалог выбора папки завершился с ошибкой: {detail}")


def _existing_dir(initial_dir: str) -> str:
    path = Path(initial_dir).expanduser()
    if path.is_dir():
        return str(path)
    home = Path.home()
    return str(home if home.is_dir() else "/")


def _apple_string(value: str) -> str:
    return '"' + value.replace("\\", "\\\\").replace('"', '\\"') + '"'


def _normalize_path(raw: str) -> str | None:
    path = raw.strip()
    if not path:
        return None
    if len(path) > 1 and path.endswith("/"):
        return path.rstrip("/")
    return path


def _pick_with_osascript(initial_dir: str, title: str) -> str | None:
    if sys.platform != "darwin":
        raise _PickerUnavailable("osascript только на macOS")
    script = (
        f"set theFolder to choose folder with prompt {_apple_string(title)} "
        f"default location POSIX file {_apple_string(initial_dir)}\n"
        "POSIX path of theFolder"
    )
    try:
        result = subprocess.run(
            ["osascript", "-e", script],
            capture_output=True,
            text=True,
            timeout=_DIALOG_TIMEOUT,
        )
    except FileNotFoundError as exc:
        raise _PickerUnavailable("osascript не найден") from exc
    if result.returncode != 0:
        stderr = result.stderr.strip()
        if "-128" in stderr or "User canceled" in stderr:
            return None
        raise _PickerUnavailable(stderr.splitlines()[-1] if stderr else "osascript error")
    return _normalize_path(result.stdout)


def _pick_with_zenity(initial_dir: str, title: str) -> str | None:
    if sys.platform == "darwin":
        raise _PickerUnavailable("zenity не используется на macOS")
    try:
        result = subprocess.run(
            [
                "zenity",
                "--file-selection",
                "--directory",
                f"--title={title}",
                f"--filename={initial_dir.rstrip('/')}/",
            ],
            capture_output=True,
            text=True,
            timeout=_DIALOG_TIMEOUT,
        )
    except FileNotFoundError as exc:
        raise _PickerUnavailable("zenity не найден") from exc
    if result.returncode != 0:
        return None
    return _normalize_path(result.stdout)


def _pick_with_kdialog(initial_dir: str, title: str) -> str | None:
    if sys.platform == "darwin":
        raise _PickerUnavailable("kdialog не используется на macOS")
    try:
        result = subprocess.run(
            ["kdialog", "--getexistingdirectory", initial_dir, title],
            capture_output=True,
            text=True,
            timeout=_DIALOG_TIMEOUT,
        )
    except FileNotFoundError as exc:
        raise _PickerUnavailable("kdialog не найден") from exc
    if result.returncode != 0:
        return None
    return _normalize_path(result.stdout)


def _pick_with_tkinter(initial_dir: str, title: str) -> str | None:
    try:
        result = subprocess.run(
            [sys.executable, "-c", _TK_SCRIPT, initial_dir, title],
            capture_output=True,
            text=True,
            timeout=_DIALOG_TIMEOUT,
        )
    except FileNotFoundError as exc:
        raise _PickerUnavailable("интерпретатор Python не найден") from exc
    if result.returncode != 0:
        detail = result.stderr.strip().splitlines()[-1] if result.stderr.strip() else "неизвестная ошибка"
        raise FolderDialogError(f"Диалог выбора папки завершился с ошибкой: {detail}")
    return _normalize_path(result.stdout)
