from __future__ import annotations

import json
import os
import shutil
from pathlib import Path

from .models import AppState


APP_NAME = "TestLab"


def ensure_directory(path: Path) -> Path:
    path.mkdir(parents=True, exist_ok=True)
    return path


def _xdg_data_home() -> Path:
    value = os.environ.get("XDG_DATA_HOME")
    if value:
        return Path(value).expanduser()
    return Path.home() / ".local" / "share"


def _xdg_state_home() -> Path:
    value = os.environ.get("XDG_STATE_HOME")
    if value:
        return Path(value).expanduser()
    return Path.home() / ".local" / "state"


def _user_profiles_dir() -> Path:
    return _xdg_data_home() / APP_NAME / "profiles"


def _user_generated_dir() -> Path:
    # Generated output is stateful scratch; keep it out of the (potentially read-only) app bundle.
    return _xdg_state_home() / APP_NAME / ".generated"


def _seed_profiles_if_needed(*, source_root: Path, target_dir: Path) -> None:
    if target_dir.exists() and any(target_dir.glob("*.json")):
        return

    source_dir = source_root / "profiles"
    if not source_dir.exists():
        return

    ensure_directory(target_dir)
    for path in source_dir.glob("*.json"):
        dest = target_dir / path.name
        if dest.exists():
            continue
        shutil.copy2(path, dest)


def profiles_dir(app_root: Path) -> Path:
    """Return a writable profiles directory.

    When packaged (e.g. AppImage/PyInstaller), app_root may be inside a read-only mount.
    We therefore store profiles under XDG_DATA_HOME and seed defaults from app_root/profiles.
    """

    target = ensure_directory(_user_profiles_dir())
    _seed_profiles_if_needed(source_root=app_root, target_dir=target)
    return target


def generated_dir(app_root: Path) -> Path:
    # app_root is kept for API compatibility; output must be writable.
    return ensure_directory(_user_generated_dir())


def list_profiles(app_root: Path) -> list[str]:
    directory = profiles_dir(app_root)
    return sorted(file.stem for file in directory.glob("*.json"))


def save_profile(app_root: Path, profile_name: str, state: AppState) -> Path:
    path = profiles_dir(app_root) / f"{profile_name}.json"
    path.write_text(json.dumps(state.to_dict(), indent=2) + "\n", encoding="utf-8")
    return path


def load_profile(app_root: Path, profile_name: str) -> AppState:
    path = profiles_dir(app_root) / f"{profile_name}.json"
    payload = json.loads(path.read_text(encoding="utf-8"))
    return AppState.from_dict(payload)
