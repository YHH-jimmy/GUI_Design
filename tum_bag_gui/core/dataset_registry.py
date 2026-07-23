from dataclasses import asdict, dataclass
from datetime import datetime, timezone
import os
from pathlib import Path
from typing import Any

import yaml


def default_dataset_config_path() -> Path:
    override = os.environ.get("TUM_BAG_GUI_DATASET_CONFIG")
    if override:
        return Path(override).expanduser()
    config_home = os.environ.get("XDG_CONFIG_HOME")
    root = Path(config_home).expanduser() if config_home else Path.home() / ".config"
    return root / "tum_bag_gui" / "datasets.yaml"


def normalize_dataset_path(path: str | Path) -> str:
    value = str(path).strip()
    if not value:
        raise ValueError("Dataset path cannot be empty")
    return str(Path(value).expanduser().resolve(strict=False))


@dataclass
class DatasetLocation:
    name: str
    path: str
    default: bool = False
    last_used: str | None = None

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "DatasetLocation":
        if not isinstance(data, dict):
            raise ValueError("Each dataset entry must be a mapping")
        name = str(data.get("name", "")).strip()
        path = normalize_dataset_path(str(data.get("path", "")))
        if not name:
            raise ValueError(f"Dataset name cannot be empty: {path}")
        default = data.get("default", False)
        if not isinstance(default, bool):
            raise ValueError(f"Dataset default flag must be boolean: {name}")
        last_used = data.get("last_used")
        if last_used is not None and not isinstance(last_used, str):
            raise ValueError(f"Dataset last_used must be text: {name}")
        return cls(name=name, path=path, default=default, last_used=last_used)

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


class DatasetRegistry:
    def __init__(self, config_path: str | Path | None = None):
        self.config_path = (
            Path(config_path).expanduser()
            if config_path is not None
            else default_dataset_config_path()
        )
        self.entries: list[DatasetLocation] = []

    def load(self) -> None:
        if not self.config_path.exists():
            self.entries = []
            return
        if not self.config_path.is_file():
            raise ValueError(f"Dataset config is not a file: {self.config_path}")
        with self.config_path.open("r", encoding="utf-8") as stream:
            data = yaml.safe_load(stream)
        if not isinstance(data, dict) or data.get("version") != 1:
            raise ValueError("Dataset config must be a mapping with version: 1")
        raw_entries = data.get("datasets", [])
        if not isinstance(raw_entries, list):
            raise ValueError("Dataset config 'datasets' must be a list")
        entries = [DatasetLocation.from_dict(item) for item in raw_entries]
        paths = [entry.path for entry in entries]
        if len(paths) != len(set(paths)):
            raise ValueError("Dataset config contains duplicate paths")
        if sum(entry.default for entry in entries) > 1:
            raise ValueError("Dataset config contains more than one default")
        self.entries = entries

    def save(self) -> None:
        self.config_path.parent.mkdir(parents=True, exist_ok=True)
        temporary_path = self.config_path.with_suffix(
            self.config_path.suffix + ".tmp"
        )
        data = {
            "version": 1,
            "datasets": [entry.to_dict() for entry in self.entries],
        }
        with temporary_path.open("w", encoding="utf-8") as stream:
            yaml.safe_dump(data, stream, sort_keys=False)
        temporary_path.replace(self.config_path)

    def ordered_entries(self) -> list[DatasetLocation]:
        return sorted(
            self.entries,
            key=lambda entry: (
                not entry.default,
                -(self._timestamp(entry.last_used)),
                entry.name.casefold(),
            ),
        )

    def get(self, path: str | Path) -> DatasetLocation | None:
        normalized = normalize_dataset_path(path)
        return next(
            (entry for entry in self.entries if entry.path == normalized),
            None,
        )

    def add(
        self,
        path: str | Path,
        name: str | None = None,
    ) -> DatasetLocation:
        normalized = normalize_dataset_path(path)
        existing = self.get(normalized)
        if existing is not None:
            self.touch(normalized)
            return existing
        display_name = str(name or Path(normalized).name or normalized).strip()
        if not display_name:
            raise ValueError("Dataset name cannot be empty")
        entry = DatasetLocation(
            name=display_name,
            path=normalized,
            default=not self.entries,
            last_used=self._now(),
        )
        self.entries.append(entry)
        return entry

    def rename(self, path: str | Path, name: str) -> None:
        entry = self._require(path)
        display_name = str(name).strip()
        if not display_name:
            raise ValueError("Dataset name cannot be empty")
        entry.name = display_name

    def relocate(self, path: str | Path, new_path: str | Path) -> DatasetLocation:
        entry = self._require(path)
        normalized = normalize_dataset_path(new_path)
        duplicate = self.get(normalized)
        if duplicate is not None and duplicate is not entry:
            raise ValueError(f"Dataset path is already registered: {normalized}")
        entry.path = normalized
        entry.last_used = self._now()
        return entry

    def remove(self, path: str | Path) -> None:
        entry = self._require(path)
        was_default = entry.default
        self.entries.remove(entry)
        if was_default and self.entries:
            self.ordered_entries()[0].default = True

    def set_default(self, path: str | Path) -> None:
        selected = self._require(path)
        for entry in self.entries:
            entry.default = entry is selected

    def touch(self, path: str | Path) -> None:
        self._require(path).last_used = self._now()

    def default_entry(self) -> DatasetLocation | None:
        return next(
            (entry for entry in self.entries if entry.default),
            self.ordered_entries()[0] if self.entries else None,
        )

    def _require(self, path: str | Path) -> DatasetLocation:
        entry = self.get(path)
        if entry is None:
            raise KeyError(f"Dataset is not registered: {path}")
        return entry

    @staticmethod
    def _now() -> str:
        return datetime.now(timezone.utc).isoformat()

    @staticmethod
    def _timestamp(value: str | None) -> float:
        if not value:
            return 0.0
        try:
            return datetime.fromisoformat(value).timestamp()
        except ValueError:
            return 0.0
