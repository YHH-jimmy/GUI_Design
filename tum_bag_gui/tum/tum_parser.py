from dataclasses import dataclass
from pathlib import Path
from typing import Iterable

import numpy as np

from .trajectory import TumTrajectory


@dataclass(frozen=True)
class TumLineIssue:
    line_number: int
    reason: str
    content: str


class TumParseError(ValueError):
    def __init__(self, path: Path, issues: Iterable[TumLineIssue]):
        self.path = Path(path)
        self.issues = tuple(issues)
        details = "\n".join(
            f"line {issue.line_number}: {issue.reason} [{issue.content}]" for issue in self.issues
        )
        super().__init__(f"Unable to parse TUM file {self.path}:\n{details}")


def _is_position_only(quaternions: np.ndarray) -> bool:
    if len(quaternions) == 0:
        return False
    identity = np.array([0.0, 0.0, 0.0, 1.0], dtype=np.float64)
    matches = np.all(np.isclose(quaternions, identity, rtol=0.0, atol=1e-6), axis=1)
    return float(np.mean(matches)) >= 0.99


def parse_tum_file(path: str | Path) -> TumTrajectory:
    source_path = Path(path).expanduser()
    if not source_path.is_file():
        raise FileNotFoundError(f"TUM file does not exist: {source_path}")

    rows: list[tuple[float, ...]] = []
    line_numbers: list[int] = []
    issues: list[TumLineIssue] = []
    for line_number, raw_line in enumerate(source_path.read_text(encoding="utf-8").splitlines(), start=1):
        stripped = raw_line.strip()
        if not stripped or stripped.startswith("#"):
            continue
        fields = stripped.split()
        if len(fields) != 8:
            issues.append(TumLineIssue(line_number, f"expected 8 fields, got {len(fields)}", stripped))
            continue
        try:
            values = tuple(float(value) for value in fields)
        except ValueError:
            issues.append(TumLineIssue(line_number, "contains a non-numeric field", stripped))
            continue
        if not np.all(np.isfinite(values)):
            issues.append(TumLineIssue(line_number, "contains NaN or infinity", stripped))
            continue
        rows.append(values)
        line_numbers.append(line_number)

    seen: dict[float, int] = {}
    for row, line_number in zip(rows, line_numbers):
        timestamp = row[0]
        if timestamp in seen:
            issues.append(
                TumLineIssue(line_number, f"duplicate timestamp (first seen on line {seen[timestamp]})", str(timestamp))
            )
        else:
            seen[timestamp] = line_number

    if not rows and not issues:
        issues.append(TumLineIssue(0, "file contains no valid poses", ""))
    if issues:
        raise TumParseError(source_path, issues)

    data = np.asarray(rows, dtype=np.float64)
    order = np.argsort(data[:, 0], kind="stable")
    data = data[order]
    quaternions = data[:, 4:8].copy()
    return TumTrajectory(
        timestamps=data[:, 0].copy(),
        positions=data[:, 1:4].copy(),
        quaternions=quaternions,
        source_path=source_path.resolve(),
        is_position_only=_is_position_only(quaternions),
    )
