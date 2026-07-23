from pathlib import Path

import pytest

from tum_bag_gui.core.dataset_registry import (
    DatasetRegistry,
    default_dataset_config_path,
)


def test_default_dataset_config_honors_xdg_config_home(
    tmp_path: Path,
    monkeypatch,
) -> None:
    monkeypatch.delenv("TUM_BAG_GUI_DATASET_CONFIG", raising=False)
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path))
    assert default_dataset_config_path() == tmp_path / "tum_bag_gui" / "datasets.yaml"


def test_registry_round_trip_default_and_recent_order(tmp_path: Path) -> None:
    config_path = tmp_path / "datasets.yaml"
    first = tmp_path / "first"
    second = tmp_path / "second"
    first.mkdir()
    second.mkdir()

    registry = DatasetRegistry(config_path)
    first_entry = registry.add(first, "First")
    second_entry = registry.add(second, "Second")
    registry.set_default(second)
    registry.touch(first)
    registry.save()

    loaded = DatasetRegistry(config_path)
    loaded.load()
    assert loaded.default_entry().path == str(second.resolve())
    assert loaded.ordered_entries()[0].name == "Second"
    assert loaded.get(first).name == first_entry.name
    assert loaded.get(second).name == second_entry.name
    assert not config_path.with_suffix(".yaml.tmp").exists()


def test_registry_rename_relocate_and_remove(tmp_path: Path) -> None:
    config_path = tmp_path / "datasets.yaml"
    original = tmp_path / "original"
    moved = tmp_path / "moved"
    other = tmp_path / "other"
    original.mkdir()
    moved.mkdir()
    other.mkdir()
    registry = DatasetRegistry(config_path)
    registry.add(original, "Original")
    registry.add(other, "Other")

    registry.rename(original, "Renamed")
    relocated = registry.relocate(original, moved)
    assert relocated.name == "Renamed"
    assert registry.get(moved) is relocated
    registry.remove(moved)
    assert registry.get(moved) is None
    assert registry.default_entry().path == str(other.resolve())


def test_registry_rejects_duplicate_paths_and_multiple_defaults(
    tmp_path: Path,
) -> None:
    config_path = tmp_path / "datasets.yaml"
    root = tmp_path / "dataset"
    root.mkdir()
    config_path.write_text(
        "version: 1\n"
        "datasets:\n"
        f"  - name: A\n    path: {root}\n    default: true\n"
        f"  - name: B\n    path: {root}\n    default: true\n",
        encoding="utf-8",
    )
    registry = DatasetRegistry(config_path)
    with pytest.raises(ValueError, match="duplicate paths"):
        registry.load()


def test_registry_rejects_invalid_version(tmp_path: Path) -> None:
    config_path = tmp_path / "datasets.yaml"
    config_path.write_text("version: 2\ndatasets: []\n", encoding="utf-8")
    with pytest.raises(ValueError, match="version: 1"):
        DatasetRegistry(config_path).load()
