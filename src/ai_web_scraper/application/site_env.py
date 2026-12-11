from __future__ import annotations

from pathlib import Path

from ai_web_scraper.acquisition.auth import Credentials

USERNAME_KEY = "AI_SCRAPER_SITE_USERNAME"
PASSWORD_KEY = "AI_SCRAPER_SITE_PASSWORD"
_MANAGED_KEYS = (USERNAME_KEY, PASSWORD_KEY)


def default_env_path() -> Path:
    return Path.cwd() / ".env"


def load_site_credentials(path: Path | None = None) -> Credentials | None:
    values = _read_env(path or default_env_path())
    username = (values.get(USERNAME_KEY) or "").strip()
    password = values.get(PASSWORD_KEY) or ""
    if not username or not password:
        return None
    return Credentials(username=username, password=password)


def save_site_credentials(username: str, password: str, path: Path | None = None) -> None:
    user = username.strip()
    if not user or not password:
        return
    target = path or default_env_path()
    values = _read_env(target)
    values[USERNAME_KEY] = user
    values[PASSWORD_KEY] = password
    _write_env(target, values)


def _read_env(path: Path) -> dict[str, str]:
    if not path.is_file():
        return {}
    result: dict[str, str] = {}
    for raw in path.read_text(encoding="utf-8").splitlines():
        line = raw.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, _, value = line.partition("=")
        key = key.strip()
        if not key:
            continue
        result[key] = _unquote(value.strip())
    return result


def _write_env(path: Path, values: dict[str, str]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    existing_lines = path.read_text(encoding="utf-8").splitlines() if path.is_file() else []
    seen: set[str] = set()
    output: list[str] = []
    for raw in existing_lines:
        stripped = raw.strip()
        if stripped and not stripped.startswith("#") and "=" in stripped:
            key = stripped.partition("=")[0].strip()
            if key in _MANAGED_KEYS:
                output.append(f"{key}={_quote(values[key])}")
                seen.add(key)
                continue
        output.append(raw)
    for key in _MANAGED_KEYS:
        if key not in seen and key in values:
            output.append(f"{key}={_quote(values[key])}")
    text = "\n".join(output).rstrip() + "\n"
    path.write_text(text, encoding="utf-8")


def _quote(value: str) -> str:
    if any(ch in value for ch in ' \t#"\''):
        return '"' + value.replace("\\", "\\\\").replace('"', '\\"') + '"'
    return value


def _unquote(value: str) -> str:
    if len(value) >= 2 and value[0] == value[-1] and value[0] in {'"', "'"}:
        inner = value[1:-1]
        return inner.replace('\\"', '"').replace("\\\\", "\\")
    return value
