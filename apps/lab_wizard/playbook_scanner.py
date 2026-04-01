from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

import yaml


@dataclass
class PlaybookInfo:
    relative_path: str
    absolute_path: Path
    display_name: str
    tags: list[str]
    description: str
    hosts_hint: str


def _extract_metadata(data: object) -> tuple[str, list[str], str]:
    if isinstance(data, list) and data and isinstance(data[0], dict):
        first = data[0]
        name = str(first.get("name", "")).strip()
        hosts = str(first.get("hosts", "")).strip()
        tags = first.get("tags", [])
        if isinstance(tags, list):
            normalized_tags = [str(tag).strip() for tag in tags if str(tag).strip()]
        else:
            normalized_tags = [str(tags).strip()] if str(tags).strip() else []
        return name, normalized_tags, hosts
    return "", [], ""


def scan_playbooks(playbooks_root: Path) -> list[PlaybookInfo]:
    matches: list[PlaybookInfo] = []
    for path in sorted(playbooks_root.rglob("*")):
        if not path.is_file() or path.suffix.lower() not in {".yml", ".yaml"}:
            continue
        if "inventory" in path.parts:
            continue
        try:
            parsed = yaml.safe_load(path.read_text(encoding="utf-8"))
        except Exception:
            parsed = None
        name, tags, hosts = _extract_metadata(parsed)
        relative_path = path.relative_to(playbooks_root.parent).as_posix()
        matches.append(
            PlaybookInfo(
                relative_path=relative_path,
                absolute_path=path,
                display_name=name or path.stem.replace("-", " ").replace("_", " ").title(),
                tags=tags,
                description=name or f"Playbook from {relative_path}",
                hosts_hint=hosts,
            )
        )
    return matches
