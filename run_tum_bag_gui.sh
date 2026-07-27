#!/usr/bin/env bash
set -Eeuo pipefail

SCRIPT_DIR="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
WORKSPACE_DIR="$(cd -- "${SCRIPT_DIR}/../.." && pwd)"
LOG_DIR="${SCRIPT_DIR}/logs"
mkdir -p "${LOG_DIR}"
LOG_FILE="${LOG_DIR}/tum_bag_gui_$(date +%Y%m%d_%H%M%S).log"

usage() {
  cat <<'EOF'
Usage: ./run_tum_bag_gui.sh [--check] [application options]

  --check    Verify ROS2, Python, GUI modules, and graphical display.
  --profile  Enable detailed performance profiling.
  --profile-level {basic,detailed}
             Enable the selected profiling level.
  --help     Show launcher and application options.

All other arguments are passed to python3 -m tum_bag_gui.main.
EOF
}

trap 'echo "TUM Bag GUI interrupted"; exit 130' INT TERM

if [[ ! -f /opt/ros/humble/setup.bash ]]; then
  echo "[FAIL] Missing ROS2 Humble environment: /opt/ros/humble/setup.bash"
  exit 1
fi
set +u
source /opt/ros/humble/setup.bash
export PYTHONNOUSERSITE=1
if [[ -f "${WORKSPACE_DIR}/install/setup.bash" ]]; then
  source "${WORKSPACE_DIR}/install/setup.bash"
fi
if [[ -f "${SCRIPT_DIR}/.venv/bin/activate" ]]; then
  source "${SCRIPT_DIR}/.venv/bin/activate"
fi
set -u
export PYTHONPATH="${SCRIPT_DIR}${PYTHONPATH:+:${PYTHONPATH}}"
export TUM_BAG_GUI_PROFILE_DIR="${SCRIPT_DIR}/logs/performance"
export TUM_BAG_GUI_RECORD_DIR="${SCRIPT_DIR}/record_video"
export TUM_BAG_GUI_SCREENSHOT_DIR="${SCRIPT_DIR}/screenshots"

platform="Linux"
if grep -qi microsoft /proc/sys/kernel/osrelease 2>/dev/null; then
  platform="WSL2"
fi

run_check() {
  local failed=0
  echo "Platform: ${platform}"
  if [[ "${ROS_DISTRO:-}" == "humble" ]]; then
    echo "[PASS] ROS2 Humble"
  else
    echo "[FAIL] ROS2 Humble (ROS_DISTRO=${ROS_DISTRO:-unset})"
    failed=1
  fi
  echo "[PASS] Python $(python3 --version 2>&1)"
  if [[ -n "${DISPLAY:-}" || -n "${WAYLAND_DISPLAY:-}" ]]; then
    echo "[PASS] DISPLAY / WAYLAND_DISPLAY"
  else
    echo "[FAIL] Missing Qt graphical display"
    failed=1
  fi
  for module in PySide6 pyqtgraph OpenGL numpy cv2 rclpy rosbag2_py cv_bridge; do
    if python3 -c "import ${module}" >/dev/null 2>&1; then
      echo "[PASS] Python module ${module}"
    else
      echo "[FAIL] Python module ${module}"
      failed=1
    fi
  done
  if command -v ffmpeg >/dev/null 2>&1; then
    echo "[PASS] FFmpeg 3D recording"
  else
    echo "[WARN] FFmpeg missing; 3D recording is unavailable"
  fi
  return "${failed}"
}

if [[ "${1:-}" == "--check" ]]; then
  run_check
  exit $?
fi
if [[ "${1:-}" == "--help" ]]; then
  usage
  echo
  python3 -m tum_bag_gui.main --help
  exit 0
fi

exec > >(tee -a "${LOG_FILE}") 2>&1
echo "Starting TUM Bag GUI on ${platform}"
echo "Log: ${LOG_FILE}"
# Normal startup deliberately skips the expensive module/display probes.  Qt creates
# the splash immediately; --check remains the explicit full environment diagnostic.
python3 -m tum_bag_gui.main "$@"
