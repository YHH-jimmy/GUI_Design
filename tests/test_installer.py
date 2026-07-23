from pathlib import Path
import subprocess


PROJECT_ROOT = Path(__file__).resolve().parents[1]
INSTALLER = PROJECT_ROOT / "install_dependencies.sh"


def test_installer_shell_syntax() -> None:
    result = subprocess.run(
        ["bash", "-n", str(INSTALLER)],
        capture_output=True,
        text=True,
        check=False,
    )
    assert result.returncode == 0, result.stderr


def test_installer_help_describes_full_bootstrap() -> None:
    result = subprocess.run(
        [str(INSTALLER), "--help"],
        capture_output=True,
        text=True,
        check=False,
    )
    assert result.returncode == 0
    normalized_output = " ".join(result.stdout.split())
    assert "--check" in normalized_output
    assert "--skip-build" in normalized_output
    assert "configures the ROS2 apt repository" in normalized_output
    assert "builds the ROS2 package" in normalized_output


def test_installer_rejects_unknown_option_without_installing() -> None:
    result = subprocess.run(
        [str(INSTALLER), "--not-a-real-option"],
        capture_output=True,
        text=True,
        check=False,
    )
    assert result.returncode != 0
    assert "Unknown option" in result.stderr
