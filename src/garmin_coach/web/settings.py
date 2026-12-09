"""Private configuration is loaded at runtime, never bundled in the demo."""

import os
from pathlib import Path

from . import postgres


def plan_dir() -> Path:
    return Path(os.environ.get("GARMIN_COACH_PLAN_DIR", ".local/training")).expanduser()


def athlete_context(limit: int | None = 4000) -> str:
    if postgres.enabled():
        saved = postgres.read_asset("private/athlete.md")
        return (
            saved[0].decode()[:limit] if saved else "No athlete profile configured. Ask for goals."
        )
    path = Path(os.environ.get("GARMIN_COACH_PROFILE", ".local/athlete.md")).expanduser()
    return (
        path.read_text()[:limit]
        if path.is_file()
        else "No athlete profile configured. Ask for goals."
    )


def session_plan() -> str | None:
    if postgres.enabled():
        saved = postgres.read_asset("private/training/sessions.json")
        return saved[0].decode() if saved else None
    path = plan_dir() / "sessions.json"
    return path.read_text() if path.is_file() else None


def current_plan() -> tuple[str, str] | None:
    if postgres.enabled():
        paths = [
            path
            for path in postgres.asset_names("private/training/")
            if path.endswith(".md") and len(path.split("/")) == 3
        ]
        if not paths:
            return None
        path = sorted(paths)[-1]
        saved = postgres.read_asset(path)
        return (Path(path).stem, saved[0].decode()) if saved else None
    local_paths = sorted(plan_dir().glob("*.md"))
    return (local_paths[-1].stem, local_paths[-1].read_text()) if local_paths else None
