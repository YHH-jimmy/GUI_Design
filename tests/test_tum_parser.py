from pathlib import Path

import numpy as np
import pytest

from tum_bag_gui.tum.tum_parser import TumParseError, parse_tum_file


def write_tum(tmp_path: Path, content: str) -> Path:
    path = tmp_path / "trajectory.tum"
    path.write_text(content, encoding="utf-8")
    return path


def test_parses_comments_blank_lines_and_sorts(tmp_path):
    path = write_tum(
        tmp_path,
        "# comment\n\n2.0 2 0 0 0 0 0 1\n1.0 1 0 0 0 0 0 1\n",
    )
    trajectory = parse_tum_file(path)
    np.testing.assert_allclose(trajectory.timestamps, [1.0, 2.0])
    np.testing.assert_allclose(trajectory.positions[:, 0], [1.0, 2.0])
    assert trajectory.is_position_only


@pytest.mark.parametrize(
    "line, reason",
    [
        ("1 2 3", "expected 8 fields"),
        ("1 0 0 bad 0 0 0 1", "non-numeric"),
        ("1 0 0 nan 0 0 0 1", "NaN or infinity"),
    ],
)
def test_reports_invalid_line_number_and_reason(tmp_path, line, reason):
    with pytest.raises(TumParseError) as caught:
        parse_tum_file(write_tum(tmp_path, f"# heading\n{line}\n"))
    assert "line 2" in str(caught.value)
    assert reason in str(caught.value)


def test_rejects_duplicate_timestamp(tmp_path):
    path = write_tum(tmp_path, "1 0 0 0 0 0 0 1\n1 1 0 0 0 0 0 1\n")
    with pytest.raises(TumParseError, match="duplicate timestamp") as caught:
        parse_tum_file(path)
    assert "line 2" in str(caught.value)


def test_detects_non_position_only_quaternions(tmp_path):
    rows = [f"{index} 0 0 0 0 0 0.7071068 0.7071068" for index in range(100)]
    trajectory = parse_tum_file(write_tum(tmp_path, "\n".join(rows)))
    assert not trajectory.is_position_only


def test_empty_file_is_an_error(tmp_path):
    with pytest.raises(TumParseError, match="no valid poses"):
        parse_tum_file(write_tum(tmp_path, "# only a comment\n"))
