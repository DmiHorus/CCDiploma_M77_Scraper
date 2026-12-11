from __future__ import annotations

import subprocess
import sys

import pytest

from ai_web_scraper.web.folder_dialog import FolderDialogError, open_folder_dialog


def _completed(stdout: str = "", stderr: str = "", returncode: int = 0) -> subprocess.CompletedProcess:
    return subprocess.CompletedProcess(args=[], returncode=returncode, stdout=stdout, stderr=stderr)


def test_open_folder_dialog_returns_the_chosen_path(monkeypatch) -> None:
    monkeypatch.setattr(
        "ai_web_scraper.web.folder_dialog.subprocess.run",
        lambda *a, **kw: _completed(stdout="/Users/bob/Downloads/course\n"),
    )
    assert open_folder_dialog("/Users/bob") == "/Users/bob/Downloads/course"


def test_open_folder_dialog_returns_none_when_cancelled(monkeypatch) -> None:
    monkeypatch.setattr("ai_web_scraper.web.folder_dialog.sys.platform", "linux")
    monkeypatch.setattr(
        "ai_web_scraper.web.folder_dialog.subprocess.run",
        lambda *a, **kw: _completed(stdout=""),
    )
    assert open_folder_dialog("/Users/bob") is None


def test_open_folder_dialog_uses_osascript_on_macos(monkeypatch) -> None:
    monkeypatch.setattr("ai_web_scraper.web.folder_dialog.sys.platform", "darwin")
    seen: list[list[str]] = []

    def fake_run(args, **kwargs):
        seen.append(list(args))
        return _completed(stdout="/Users/bob/Downloads/\n")

    monkeypatch.setattr("ai_web_scraper.web.folder_dialog.subprocess.run", fake_run)
    assert open_folder_dialog("/Users/bob") == "/Users/bob/Downloads"
    assert seen[0][0] == "osascript"


def test_osascript_user_cancel_returns_none(monkeypatch) -> None:
    monkeypatch.setattr("ai_web_scraper.web.folder_dialog.sys.platform", "darwin")
    monkeypatch.setattr(
        "ai_web_scraper.web.folder_dialog.subprocess.run",
        lambda *a, **kw: _completed(returncode=1, stderr="User canceled. (-128)"),
    )
    assert open_folder_dialog("/Users/bob") is None


def test_falls_back_to_tkinter_when_osascript_is_missing(monkeypatch) -> None:
    monkeypatch.setattr("ai_web_scraper.web.folder_dialog.sys.platform", "darwin")
    seen: list[str] = []

    def fake_run(args, **kwargs):
        seen.append(args[0])
        if args[0] == "osascript":
            raise FileNotFoundError("osascript")
        return _completed(stdout="/chosen\n")

    monkeypatch.setattr("ai_web_scraper.web.folder_dialog.subprocess.run", fake_run)
    assert open_folder_dialog("/Users/bob") == "/chosen"
    assert seen == ["osascript", sys.executable]


def test_open_folder_dialog_raises_on_nonzero_exit(monkeypatch) -> None:
    monkeypatch.setattr("ai_web_scraper.web.folder_dialog.sys.platform", "linux")

    def fake_run(args, **kwargs):
        if args[0] in {"zenity", "kdialog"}:
            raise FileNotFoundError(args[0])
        return _completed(returncode=1, stderr="ModuleNotFoundError: no module named tkinter")

    monkeypatch.setattr("ai_web_scraper.web.folder_dialog.subprocess.run", fake_run)
    with pytest.raises(FolderDialogError):
        open_folder_dialog("/Users/bob")


def test_open_folder_dialog_raises_on_timeout(monkeypatch) -> None:
    def _raise(*a, **kw):
        raise subprocess.TimeoutExpired(cmd="python", timeout=300)

    monkeypatch.setattr("ai_web_scraper.web.folder_dialog.subprocess.run", _raise)
    with pytest.raises(FolderDialogError):
        open_folder_dialog("/Users/bob")


def test_open_folder_dialog_raises_when_subprocess_cannot_start(monkeypatch) -> None:
    monkeypatch.setattr("ai_web_scraper.web.folder_dialog.sys.platform", "linux")

    def _raise(*a, **kw):
        raise OSError("no such file or directory")

    monkeypatch.setattr("ai_web_scraper.web.folder_dialog.subprocess.run", _raise)
    with pytest.raises(FolderDialogError):
        open_folder_dialog("/Users/bob")
