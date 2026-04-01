from __future__ import annotations

import json
from pathlib import Path

from .models import AppState


def ensure_directory(path: Path) -> Path:
    path.mkdir(parents=True, exist_ok=True)
    return path


def profiles_dir(app_root: Path) -> Path:
    return ensure_directory(app_root / "profiles")


def generated_dir(app_root: Path) -> Path:
    return ensure_directory(app_root / ".generated")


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
