import os
from pathlib import Path
import shutil
import subprocess


PROJECT_ROOT = Path(__file__).resolve().parents[1]
GIT_CONTROL_SOURCE = PROJECT_ROOT / "git_control"
BRANCH = "tum_bag_gui_v1"


def run(
    command: list[str],
    *,
    cwd: Path,
    env: dict[str, str] | None = None,
    check: bool = True,
) -> subprocess.CompletedProcess[str]:
    result = subprocess.run(
        command,
        cwd=cwd,
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )
    if check and result.returncode != 0:
        raise AssertionError(
            f"Command failed: {' '.join(command)}\nstdout:\n{result.stdout}\nstderr:\n{result.stderr}"
        )
    return result


def configure_test_identity(repository: Path) -> None:
    run(["git", "config", "user.name", "Test User"], cwd=repository)
    run(["git", "config", "user.email", "test@example.com"], cwd=repository)


def create_bare_remote(tmp_path: Path) -> Path:
    seed = tmp_path / "seed"
    seed.mkdir()
    run(["git", "init", "-b", BRANCH], cwd=seed)
    configure_test_identity(seed)
    (seed / "README.md").write_text("remote version\n", encoding="utf-8")
    run(["git", "add", "README.md"], cwd=seed)
    run(["git", "commit", "-m", "Initial remote"], cwd=seed)

    remote = tmp_path / "remote.git"
    run(["git", "clone", "--bare", str(seed), str(remote)], cwd=tmp_path)
    return remote


def create_test_project(tmp_path: Path, remote: Path) -> tuple[Path, dict[str, str]]:
    project = tmp_path / "project"
    project.mkdir()
    shutil.copytree(GIT_CONTROL_SOURCE, project / "git_control")
    (project / "README.md").write_text("local version\n", encoding="utf-8")
    environment = os.environ.copy()
    environment.update(
        {
            "TUM_BAG_GUI_GIT_REMOTE": str(remote),
            "TUM_BAG_GUI_GIT_BRANCH": BRANCH,
            "TUM_BAG_GUI_USE_WINDOWS_GIT": "0",
        }
    )
    return project, environment


def test_git_control_shell_syntax_and_help() -> None:
    for script_name in ("git_project.sh", "create.sh", "push.sh", "update.sh"):
        result = run(
            ["bash", "-n", str(GIT_CONTROL_SOURCE / script_name)],
            cwd=PROJECT_ROOT,
            check=False,
        )
        assert result.returncode == 0, result.stderr

    help_result = run(
        [str(GIT_CONTROL_SOURCE / "git_project.sh"), "--help"],
        cwd=PROJECT_ROOT,
    )
    assert "create" in help_result.stdout
    assert "push" in help_result.stdout
    assert "update" in help_result.stdout


def test_create_preserves_files_and_pushes_changes(tmp_path: Path) -> None:
    remote = create_bare_remote(tmp_path)
    project, environment = create_test_project(tmp_path, remote)

    create_result = run(
        [str(project / "git_control" / "create.sh")],
        cwd=project,
        env=environment,
    )
    assert "without overwriting project files" in create_result.stdout
    assert (project / "README.md").read_text(encoding="utf-8") == "local version\n"
    assert run(["git", "branch", "--show-current"], cwd=project).stdout.strip() == BRANCH

    push_result = run(
        [
            str(project / "git_control" / "push.sh"),
            "--yes",
            "--message",
            "Update local version",
        ],
        cwd=project,
        env=environment,
    )
    assert "Changes pushed" in push_result.stdout
    remote_readme = run(
        ["git", f"--git-dir={remote}", "show", f"{BRANCH}:README.md"],
        cwd=tmp_path,
    )
    assert remote_readme.stdout == "local version\n"


def test_push_blocks_bag_payload(tmp_path: Path) -> None:
    remote = create_bare_remote(tmp_path)
    project, environment = create_test_project(tmp_path, remote)
    run([str(project / "git_control" / "create.sh")], cwd=project, env=environment)
    (project / "recording.db3").write_bytes(b"not a real bag")

    result = run(
        [str(project / "git_control" / "push.sh"), "--yes", "Unsafe payload"],
        cwd=project,
        env=environment,
        check=False,
    )
    assert result.returncode != 0
    assert "Research data file" in result.stderr
    assert not run(
        ["git", "ls-files", "--error-unmatch", "recording.db3"],
        cwd=project,
        check=False,
    ).returncode == 0


def test_update_pulls_commit_from_another_clone(tmp_path: Path) -> None:
    remote = create_bare_remote(tmp_path)
    project, environment = create_test_project(tmp_path, remote)
    run([str(project / "git_control" / "create.sh")], cwd=project, env=environment)

    contributor = tmp_path / "contributor"
    run(["git", "clone", "--branch", BRANCH, str(remote), str(contributor)], cwd=tmp_path)
    configure_test_identity(contributor)
    (contributor / "remote_update.txt").write_text("new remote data\n", encoding="utf-8")
    run(["git", "add", "remote_update.txt"], cwd=contributor)
    run(["git", "commit", "-m", "Remote update"], cwd=contributor)
    run(["git", "push", "origin", BRANCH], cwd=contributor)

    update_result = run(
        [str(project / "git_control" / "update.sh")],
        cwd=project,
        env=environment,
    )
    assert "Project updated" in update_result.stdout
    assert (project / "remote_update.txt").read_text(encoding="utf-8") == "new remote data\n"
