from __future__ import annotations

from pathlib import Path

from ai_web_scraper.config import AppConfig, default_downloads_dir


def test_default_downloads_dir_falls_back_to_home_downloads_on_non_linux(monkeypatch, tmp_path: Path) -> None:
    monkeypatch.setattr("ai_web_scraper.config.sys.platform", "darwin")
    monkeypatch.setattr(Path, "home", lambda: tmp_path)
    assert default_downloads_dir() == str(tmp_path / "Downloads")


def test_default_downloads_dir_falls_back_when_no_xdg_config(monkeypatch, tmp_path: Path) -> None:
    monkeypatch.setattr("ai_web_scraper.config.sys.platform", "linux")
    monkeypatch.setattr(Path, "home", lambda: tmp_path)
    assert default_downloads_dir() == str(tmp_path / "Downloads")


def test_default_downloads_dir_reads_xdg_user_dirs_on_linux(monkeypatch, tmp_path: Path) -> None:
    monkeypatch.setattr("ai_web_scraper.config.sys.platform", "linux")
    monkeypatch.setattr(Path, "home", lambda: tmp_path)
    real_downloads = tmp_path / "МоиЗагрузки"
    real_downloads.mkdir()
    config_dir = tmp_path / ".config"
    config_dir.mkdir()
    (config_dir / "user-dirs.dirs").write_text(
        'XDG_DOWNLOAD_DIR="$HOME/МоиЗагрузки"\n', encoding="utf-8"
    )
    assert default_downloads_dir() == str(real_downloads)


def test_default_downloads_dir_ignores_xdg_entry_pointing_nowhere(monkeypatch, tmp_path: Path) -> None:
    monkeypatch.setattr("ai_web_scraper.config.sys.platform", "linux")
    monkeypatch.setattr(Path, "home", lambda: tmp_path)
    config_dir = tmp_path / ".config"
    config_dir.mkdir()
    (config_dir / "user-dirs.dirs").write_text(
        'XDG_DOWNLOAD_DIR="$HOME/does-not-exist"\n', encoding="utf-8"
    )
    assert default_downloads_dir() == str(tmp_path / "Downloads")


def test_output_config_defaults_to_downloads_dir() -> None:
    assert AppConfig().output.directory == default_downloads_dir()
