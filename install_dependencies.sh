#!/usr/bin/env bash
set -Eeuo pipefail

readonly ROS_DISTRO_NAME="humble"
readonly SUPPORTED_UBUNTU_VERSION="22.04"
readonly SCRIPT_DIR="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
readonly SOURCE_DIR="$(cd -- "${SCRIPT_DIR}/.." && pwd)"
readonly WORKSPACE_DIR="$(cd -- "${SCRIPT_DIR}/../.." && pwd)"
readonly VENV_DIR="${SCRIPT_DIR}/.venv"

CHECK_ONLY=0
SKIP_BUILD=0

usage() {
  cat <<'EOF'
Usage: ./install_dependencies.sh [options]

Bootstrap TUM Bag GUI on Ubuntu 22.04 or WSL Ubuntu 22.04.

Options:
  --check       Check the complete environment without changing the system.
  --skip-build  Install dependencies but do not run colcon build.
  --help        Show this help.

Normal execution configures the ROS2 apt repository when needed, installs ROS2
Humble and system packages, creates .venv, installs Python requirements, builds
the ROS2 package, and validates the resulting environment.
EOF
}

log_step() {
  printf '\n==> %s\n' "$1"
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

run_as_root() {
  if [[ "${EUID}" -eq 0 ]]; then
    "$@"
  else
    sudo "$@"
  fi
}

is_package_installed() {
  dpkg-query -W -f='${Status}' "$1" 2>/dev/null | grep -q "ok installed"
}

validate_platform() {
  [[ -f /etc/os-release ]] || fail "Unsupported system: /etc/os-release is missing."

  # shellcheck disable=SC1091
  source /etc/os-release
  [[ "${ID:-}" == "ubuntu" ]] || fail "Only Ubuntu is supported (detected ${ID:-unknown})."
  [[ "${VERSION_ID:-}" == "${SUPPORTED_UBUNTU_VERSION}" ]] ||
    fail "Ubuntu ${SUPPORTED_UBUNTU_VERSION} is required (detected ${VERSION_ID:-unknown})."
  [[ "${VERSION_CODENAME:-}" == "jammy" ]] ||
    fail "Ubuntu Jammy is required (detected ${VERSION_CODENAME:-unknown})."

  local architecture
  architecture="$(dpkg --print-architecture)"
  case "${architecture}" in
    amd64 | arm64) ;;
    *) fail "ROS2 Humble binary packages do not support architecture ${architecture} here." ;;
  esac

  if grep -qi microsoft /proc/sys/kernel/osrelease 2>/dev/null; then
    pass "WSL Ubuntu ${VERSION_ID} (${architecture})"
  else
    pass "Ubuntu ${VERSION_ID} (${architecture})"
  fi
}

check_sudo() {
  if [[ "${EUID}" -ne 0 ]]; then
    command -v sudo >/dev/null 2>&1 || fail "sudo is required for system package installation."
    sudo -v
  fi
}

configure_ros_repository() {
  if apt-cache show "ros-${ROS_DISTRO_NAME}-rclpy" >/dev/null 2>&1; then
    pass "ROS2 apt repository is already available"
    return
  fi

  log_step "Configuring the official ROS2 apt repository"
  run_as_root add-apt-repository -y universe

  local release_version
  release_version="$(
    curl -fsSL https://api.github.com/repos/ros-infrastructure/ros-apt-source/releases/latest |
      python3 -c 'import json, sys; print(json.load(sys.stdin)["tag_name"])'
  )"
  [[ -n "${release_version}" ]] || fail "Could not determine the ros2-apt-source release."

  local apt_source_deb
  apt_source_deb="/tmp/ros2-apt-source_${release_version}.jammy_all.deb"
  curl -fL \
    "https://github.com/ros-infrastructure/ros-apt-source/releases/download/${release_version}/ros2-apt-source_${release_version}.jammy_all.deb" \
    -o "${apt_source_deb}"
  run_as_root dpkg -i "${apt_source_deb}"
  run_as_root apt-get update

  apt-cache show "ros-${ROS_DISTRO_NAME}-rclpy" >/dev/null 2>&1 ||
    fail "ROS2 apt repository was configured, but Humble packages are unavailable."
  pass "Official ROS2 apt repository configured"
}

install_system_dependencies() {
  log_step "Installing system and ROS2 dependencies"
  run_as_root apt-get install -y \
    curl \
    ffmpeg \
    software-properties-common \
    python3-colcon-common-extensions \
    python3-numpy \
    python3-opencv \
    python3-opengl \
    python3-pip \
    python3-rosdep \
    python3-scipy \
    python3-venv \
    python3-yaml \
    libegl1 \
    libgl1 \
    libxcb-cursor0 \
    libxkbcommon-x11-0 \
    "ros-${ROS_DISTRO_NAME}-ros-base" \
    "ros-${ROS_DISTRO_NAME}-rosbag2-py" \
    "ros-${ROS_DISTRO_NAME}-rosbag2-storage-default-plugins" \
    "ros-${ROS_DISTRO_NAME}-cv-bridge" \
    "ros-${ROS_DISTRO_NAME}-sensor-msgs" \
    "ros-${ROS_DISTRO_NAME}-rclpy"
}

create_python_environment() {
  log_step "Creating the project Python environment"
  if [[ -f "${VENV_DIR}/pyvenv.cfg" ]] &&
    ! grep -Eq '^include-system-site-packages[[:space:]]*=[[:space:]]*true$' "${VENV_DIR}/pyvenv.cfg"; then
    local backup_dir
    backup_dir="${VENV_DIR}.backup.$(date +%Y%m%d_%H%M%S)"
    warn "Existing .venv cannot access ROS2 packages; moving it to ${backup_dir}."
    mv "${VENV_DIR}" "${backup_dir}"
  fi

  if [[ ! -x "${VENV_DIR}/bin/python" ]]; then
    python3 -m venv --system-site-packages "${VENV_DIR}"
  fi

  export PYTHONNOUSERSITE=1
  "${VENV_DIR}/bin/python" -m pip install --upgrade pip wheel
  "${VENV_DIR}/bin/python" -m pip install \
    --upgrade-strategy only-if-needed \
    -r "${SCRIPT_DIR}/requirements.txt"
  pass "Python virtual environment ready"
}

build_workspace_package() {
  if [[ "${SKIP_BUILD}" -eq 1 ]]; then
    warn "Skipping colcon build by request."
    return
  fi

  if [[ "$(basename "${SOURCE_DIR}")" != "src" ]]; then
    warn "Package is not under a workspace src/ directory; skipping colcon build."
    warn "The source launcher remains available at ${SCRIPT_DIR}/run_tum_bag_gui.sh."
    return
  fi

  log_step "Building tum_bag_gui with colcon"
  set +u
  # shellcheck disable=SC1091
  source "/opt/ros/${ROS_DISTRO_NAME}/setup.bash"
  set -u
  (
    cd "${WORKSPACE_DIR}"
    colcon build --packages-select tum_bag_gui --symlink-install
  )
  pass "ROS2 package built in ${WORKSPACE_DIR}"
}

validate_imports() {
  set +u
  # shellcheck disable=SC1091
  source "/opt/ros/${ROS_DISTRO_NAME}/setup.bash"
  if [[ -f "${WORKSPACE_DIR}/install/setup.bash" ]]; then
    # shellcheck disable=SC1091
    source "${WORKSPACE_DIR}/install/setup.bash"
  fi
  # shellcheck disable=SC1091
  source "${VENV_DIR}/bin/activate"
  set -u

  export PYTHONNOUSERSITE=1
  export PYTHONPATH="${SCRIPT_DIR}${PYTHONPATH:+:${PYTHONPATH}}"
  python3 - <<'PY'
import cv2
import cv_bridge
import numpy
import OpenGL
import PySide6
import pyqtgraph
import rclpy
import rosbag2_py
import scipy
import yaml
import tum_bag_gui

print(f"Dependency import check passed (tum_bag_gui {tum_bag_gui.__version__}).")
PY
  python3 -m tum_bag_gui.main --help >/dev/null
  command -v ffmpeg >/dev/null
  bash -n "${SCRIPT_DIR}/run_tum_bag_gui.sh"
  pass "Python imports, FFmpeg, CLI, and launcher syntax"

  if [[ -n "${DISPLAY:-}" || -n "${WAYLAND_DISPLAY:-}" ]]; then
    pass "Graphical display environment"
  else
    warn "No DISPLAY or WAYLAND_DISPLAY detected; GUI launch was not tested."
  fi
}

check_environment() {
  local failed=0
  local required_packages=(
    curl
    ffmpeg
    software-properties-common
    python3-colcon-common-extensions
    python3-numpy
    python3-opencv
    python3-opengl
    python3-pip
    python3-rosdep
    python3-scipy
    python3-venv
    python3-yaml
    libegl1
    libgl1
    libxcb-cursor0
    libxkbcommon-x11-0
    ros-humble-ros-base
    ros-humble-rosbag2-py
    ros-humble-rosbag2-storage-default-plugins
    ros-humble-cv-bridge
    ros-humble-rclpy
    ros-humble-sensor-msgs
  )

  log_step "Checking installed system packages"
  local package
  for package in "${required_packages[@]}"; do
    if is_package_installed "${package}"; then
      pass "${package}"
    else
      printf '[MISSING] %s\n' "${package}" >&2
      failed=1
    fi
  done

  if [[ -f "/opt/ros/${ROS_DISTRO_NAME}/setup.bash" ]]; then
    pass "ROS2 Humble environment"
  else
    printf '[MISSING] ROS2 Humble environment\n' >&2
    failed=1
  fi

  if [[ -x "${VENV_DIR}/bin/python" ]]; then
    pass "Project .venv"
  else
    printf '[MISSING] Project .venv\n' >&2
    failed=1
  fi

  if [[ "$(basename "${SOURCE_DIR}")" == "src" ]]; then
    if [[ -f "${WORKSPACE_DIR}/install/tum_bag_gui/share/tum_bag_gui/package.xml" ]]; then
      pass "colcon workspace installation"
    else
      printf '[MISSING] colcon workspace installation\n' >&2
      failed=1
    fi
  else
    warn "Package is outside a workspace src/ directory; colcon build check skipped."
  fi

  if [[ "${failed}" -eq 0 ]]; then
    validate_imports
    printf '\nEnvironment check completed successfully.\n'
  else
    printf '\nEnvironment is incomplete. Run ./install_dependencies.sh to install it.\n' >&2
    return 1
  fi
}

while [[ "$#" -gt 0 ]]; do
  case "$1" in
    --check)
      CHECK_ONLY=1
      ;;
    --skip-build)
      SKIP_BUILD=1
      ;;
    --help | -h)
      usage
      exit 0
      ;;
    *)
      usage >&2
      fail "Unknown option: $1"
      ;;
  esac
  shift
done

log_step "Validating platform"
validate_platform

if [[ "${CHECK_ONLY}" -eq 1 ]]; then
  check_environment
  exit $?
fi

check_sudo

log_step "Refreshing Ubuntu package metadata"
run_as_root apt-get update
run_as_root apt-get install -y curl software-properties-common
configure_ros_repository
install_system_dependencies

[[ -f "/opt/ros/${ROS_DISTRO_NAME}/setup.bash" ]] ||
  fail "ROS2 Humble setup file is missing after installation."

create_python_environment
build_workspace_package

log_step "Validating the completed installation"
validate_imports

printf '\nTUM Bag GUI installation completed successfully.\n'
printf 'Run: %s/run_tum_bag_gui.sh --check\n' "${SCRIPT_DIR}"
printf 'Then: %s/run_tum_bag_gui.sh\n' "${SCRIPT_DIR}"
