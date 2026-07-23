from dataclasses import dataclass
from pathlib import Path

import numpy as np


@dataclass(frozen=True)
class TumTrajectory:
    timestamps: np.ndarray
    positions: np.ndarray
    quaternions: np.ndarray
    source_path: Path
    is_position_only: bool

    def __post_init__(self) -> None:
        count = len(self.timestamps)
        if self.timestamps.shape != (count,):
            raise ValueError("timestamps must have shape (N,)")
        if self.positions.shape != (count, 3):
            raise ValueError("positions must have shape (N, 3)")
        if self.quaternions.shape != (count, 4):
            raise ValueError("quaternions must have shape (N, 4)")

    def __len__(self) -> int:
        return len(self.timestamps)
