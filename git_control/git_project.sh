#!/usr/bin/env bash
set -Eeuo pipefail

readonly SCRIPT_DIR="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
readonly PROJECT_ROOT="$(cd -- "${SCRIPT_DIR}/.." && pwd)"
readonly REMOTE_NAME="origin"
readonly REMOTE_URL="${TUM_BAG_GUI_GIT_REMOTE:-https://github.com/YHH-jimmy/GUI_Design.git}"
readonly BRANCH_NAME="${TUM_BAG_GUI_GIT_BRANCH:-tum_bag_gui_v1}"
readonly MAX_FILE_MB="${TUM_BAG_GUI_GIT_MAX_FILE_MB:-50}"
readonly DEFAULT_USER_NAME="${TUM_BAG_GUI_GIT_USER_NAME:-YHH-jimmy}"
readonly DEFAULT_USER_EMAIL="${TUM_BAG_GUI_GIT_USER_EMAIL:-YHH-jimmy@users.noreply.github.com}"

usage() {
  cat <<'EOF'
Usage: ./git_control/git_project.sh <command> [options]

Commands:
  create              Connect this project folder to the configured repository.
  push [message]      Review, commit, and push all project changes.
    --yes             Skip the confirmation prompt.
  update              Pull the configured branch with rebase and autostash.
  status              Show branch, remote, working tree, and recent commits.
  help                Show this help.

Environment overrides:
  TUM_BAG_GUI_GIT_REMOTE       Repository URL.
  TUM_BAG_GUI_GIT_BRANCH       Managed branch.
  TUM_BAG_GUI_GIT_MAX_FILE_MB  Maximum file size accepted by push.
  TUM_BAG_GUI_GIT_USER_NAME    Local commit author name.
  TUM_BAG_GUI_GIT_USER_EMAIL   Local commit author email.
  TUM_BAG_GUI_USE_WINDOWS_GIT  Set to 0 to disable Windows Git push on WSL.
EOF
}

pass() {
  printf '[PASS] %s\n' "$1"
}

warn() {
  printf '[WARN] %s\n' "$1" >&2
}

fail() {
  printf '[FAIL] %s\n' "$1" >&2
  exit 1
}

require_git() {
  command -v git >/dev/null 2>&1 || fail "git is not installed."
  [[ "${MAX_FILE_MB}" =~ ^[1-9][0-9]*$ ]] ||
    fail "TUM_BAG_GUI_GIT_MAX_FILE_MB must be a positive integer."
}

repository_root() {
  git -C "${PROJECT_ROOT}" rev-parse --show-toplevel 2>/dev/null
}

ensure_project_repository() {
  local root
  root="$(repository_root || true)"
  [[ -n "${root}" ]] || fail "Git is not initialized. Run ./git_control/create.sh first."
  root="$(cd -- "${root}" && pwd -P)"
  [[ "${root}" == "$(cd -- "${PROJECT_ROOT}" && pwd -P)" ]] ||
    fail "Git root is ${root}, not this project. Refusing to manage a parent repository."
}

current_branch() {
  git -C "${PROJECT_ROOT}" branch --show-current
}

ensure_managed_branch() {
  local branch
  branch="$(current_branch)"
  [[ "${branch}" == "${BRANCH_NAME}" ]] ||
    fail "Current branch is ${branch:-detached}; expected ${BRANCH_NAME}."
}

ensure_remote() {
  local current_url
  current_url="$(git -C "${PROJECT_ROOT}" remote get-url "${REMOTE_NAME}" 2>/dev/null || true)"
  if [[ -z "${current_url}" ]]; then
    git -C "${PROJECT_ROOT}" remote add "${REMOTE_NAME}" "${REMOTE_URL}"
    pass "Added remote ${REMOTE_NAME}: ${REMOTE_URL}"
  elif [[ "${current_url}" != "${REMOTE_URL}" ]]; then
    fail "Remote ${REMOTE_NAME} is ${current_url}; expected ${REMOTE_URL}."
  fi
}

configure_identity() {
  if ! git -C "${PROJECT_ROOT}" config user.name >/dev/null 2>&1; then
    git -C "${PROJECT_ROOT}" config user.name "${DEFAULT_USER_NAME}"
    pass "Configured local Git author: ${DEFAULT_USER_NAME}"
  fi
  if ! git -C "${PROJECT_ROOT}" config user.email >/dev/null 2>&1; then
    git -C "${PROJECT_ROOT}" config user.email "${DEFAULT_USER_EMAIL}"
    pass "Configured local Git email: ${DEFAULT_USER_EMAIL}"
  fi
}

remote_branch_state() {
  local output
  local status
  set +e
  output="$(git ls-remote --exit-code --heads "${REMOTE_URL}" "refs/heads/${BRANCH_NAME}" 2>&1)"
  status=$?
  set -e

  case "${status}" in
    0) return 0 ;;
    2) return 2 ;;
    *) fail "Cannot access ${REMOTE_URL}: ${output}" ;;
  esac
}

create_repository() {
  local root
  root="$(repository_root || true)"
  if [[ -n "${root}" ]]; then
    ensure_project_repository
    ensure_managed_branch
    ensure_remote
    configure_identity
    pass "Git control is already initialized"
    git -C "${PROJECT_ROOT}" status --short --branch
    return
  fi

  [[ ! -e "${PROJECT_ROOT}/.git" ]] ||
    fail "${PROJECT_ROOT}/.git exists but is not a usable repository."

  printf 'Repository : %s\n' "${REMOTE_URL}"
  printf 'Branch     : %s\n' "${BRANCH_NAME}"
  printf 'Project    : %s\n' "${PROJECT_ROOT}"

  if remote_branch_state; then
    local temporary_root
    temporary_root="$(mktemp -d "${TMPDIR:-/tmp}/tum-bag-git.XXXXXX")"
    git clone \
      --no-checkout \
      --single-branch \
      --branch "${BRANCH_NAME}" \
      "${REMOTE_URL}" \
      "${temporary_root}/repository"
    mv "${temporary_root}/repository/.git" "${PROJECT_ROOT}/.git"
    rmdir "${temporary_root}/repository"
    rmdir "${temporary_root}"
    git -C "${PROJECT_ROOT}" read-tree HEAD
    pass "Connected existing remote branch without overwriting project files"
  else
    git -C "${PROJECT_ROOT}" init -b "${BRANCH_NAME}"
    git -C "${PROJECT_ROOT}" remote add "${REMOTE_NAME}" "${REMOTE_URL}"
    pass "Initialized a new local branch; the first push will create it remotely"
  fi

  configure_identity
  git -C "${PROJECT_ROOT}" status --short --branch
}

collect_changed_paths() {
  {
    git -C "${PROJECT_ROOT}" diff --name-only -z
    git -C "${PROJECT_ROOT}" diff --cached --name-only -z
    git -C "${PROJECT_ROOT}" ls-files --others --exclude-standard -z
  }
}

validate_push_files() {
  local maximum_bytes=$((MAX_FILE_MB * 1024 * 1024))
  local path
  local lower_path
  local size
  local blocked=0
  declare -A checked_paths=()

  while IFS= read -r -d '' path; do
    [[ -n "${path}" ]] || continue
    [[ -z "${checked_paths[${path}]+x}" ]] || continue
    checked_paths["${path}"]=1
    [[ -f "${PROJECT_ROOT}/${path}" ]] || continue

    lower_path="${path,,}"
    case "${lower_path}" in
      *.bag | *.db3 | *.mcap | *.sqlite | *.sqlite3)
        printf '[BLOCKED] Research data file: %s\n' "${path}" >&2
        blocked=1
        continue
        ;;
    esac

    size="$(stat -c '%s' "${PROJECT_ROOT}/${path}")"
    if ((size > maximum_bytes)); then
      printf '[BLOCKED] File exceeds %s MB: %s\n' "${MAX_FILE_MB}" "${path}" >&2
      blocked=1
    fi
  done < <(collect_changed_paths)

  [[ "${blocked}" -eq 0 ]] ||
    fail "Push cancelled. Add generated/research files to .gitignore or move them outside the project."
}

confirm_push() {
  local answer
  printf '\nThe following changes will be committed and pushed:\n'
  git -C "${PROJECT_ROOT}" status --short
  printf '\nContinue? [y/N] '
  read -r answer
  case "${answer}" in
    y | Y | yes | YES) ;;
    *) fail "Push cancelled by user." ;;
  esac
}

push_with_available_credentials() {
  if grep -qi microsoft /proc/sys/kernel/osrelease 2>/dev/null &&
    [[ "${TUM_BAG_GUI_USE_WINDOWS_GIT:-1}" != "0" ]] &&
    command -v git.exe >/dev/null 2>&1 &&
    command -v wslpath >/dev/null 2>&1; then
    local windows_root
    windows_root="$(wslpath -m "${PROJECT_ROOT}")"
    git.exe \
      -c "safe.directory=${windows_root}" \
      -C "${windows_root}" \
      push -u "${REMOTE_NAME}" "${BRANCH_NAME}"
  else
    git -C "${PROJECT_ROOT}" push -u "${REMOTE_NAME}" "${BRANCH_NAME}"
  fi
}

push_changes() {
  local assume_yes=0
  local message=""

  while [[ "$#" -gt 0 ]]; do
    case "$1" in
      --yes)
        assume_yes=1
        ;;
      --message)
        shift
        [[ "$#" -gt 0 ]] || fail "--message requires text."
        message="$1"
        ;;
      -*)
        fail "Unknown push option: $1"
        ;;
      *)
        [[ -z "${message}" ]] || fail "Only one commit message may be provided."
        message="$1"
        ;;
    esac
    shift
  done

  ensure_project_repository
  ensure_managed_branch
  ensure_remote
  configure_identity

  if [[ -z "$(git -C "${PROJECT_ROOT}" status --porcelain)" ]]; then
    pass "No local changes to push"
    return
  fi

  validate_push_files
  if [[ "${assume_yes}" -eq 0 ]]; then
    confirm_push
  fi

  git -C "${PROJECT_ROOT}" add --all
  printf '\nCommit summary:\n'
  git -C "${PROJECT_ROOT}" diff --cached --stat

  if [[ -z "${message}" ]]; then
    message="Update TUM Bag GUI $(date '+%Y-%m-%d %H:%M')"
  fi
  git -C "${PROJECT_ROOT}" commit -m "${message}"

  if remote_branch_state; then
    git -C "${PROJECT_ROOT}" pull --rebase "${REMOTE_NAME}" "${BRANCH_NAME}"
  fi
  push_with_available_credentials
  pass "Changes pushed to ${REMOTE_NAME}/${BRANCH_NAME}"
}

update_project() {
  ensure_project_repository
  ensure_managed_branch
  ensure_remote
  remote_branch_state ||
    fail "Remote branch ${BRANCH_NAME} does not exist yet. Run push.sh first."

  git -C "${PROJECT_ROOT}" pull --rebase --autostash "${REMOTE_NAME}" "${BRANCH_NAME}"
  pass "Project updated from ${REMOTE_NAME}/${BRANCH_NAME}"
  git -C "${PROJECT_ROOT}" status --short --branch
}

show_status() {
  ensure_project_repository
  printf 'Project    : %s\n' "${PROJECT_ROOT}"
  printf 'Branch     : %s\n' "$(current_branch)"
  printf 'Remote     : %s\n' "$(git -C "${PROJECT_ROOT}" remote get-url "${REMOTE_NAME}" 2>/dev/null || printf 'not configured')"
  printf '\nWorking tree:\n'
  git -C "${PROJECT_ROOT}" status --short --branch
  printf '\nRecent commits:\n'
  git -C "${PROJECT_ROOT}" log -5 --oneline --decorate
}

require_git
command_name="${1:-help}"
if [[ "$#" -gt 0 ]]; then
  shift
fi

case "${command_name}" in
  create) create_repository "$@" ;;
  push) push_changes "$@" ;;
  update) update_project "$@" ;;
  status) show_status "$@" ;;
  help | --help | -h) usage ;;
  *)
    usage >&2
    fail "Unknown command: ${command_name}"
    ;;
esac
