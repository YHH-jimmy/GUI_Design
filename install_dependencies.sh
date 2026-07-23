#!/usr/bin/env bash
set -Eeuo pipefail

SCRIPT_DIR="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
if [[ ! -f /etc/os-release ]]; then
  echo "Unsupported system: /etc/os-release is missing"
  exit 1
fi
source /etc/os-release
if [[ "${ID:-}" != "ubuntu" || "${VERSION_ID:-}" != "22.04" ]]; then
  echo "This installer supports Ubuntu 22.04 and WSL Ubuntu 22.04 only."
  exit 1
fi

sudo apt-get update
sudo apt-get install -y \
  python3-venv \
  python3-pip \
  python3-opencv \
  python3-opengl \
  ros-humble-rosbag2-py \
  ros-humble-cv-bridge \
  ros-humble-sensor-msgs \
  ros-humble-rclpy

python3 -m venv --system-site-packages "${SCRIPT_DIR}/.venv"
export PYTHONNOUSERSITE=1
"${SCRIPT_DIR}/.venv/bin/python" -m pip install --upgrade pip wheel
"${SCRIPT_DIR}/.venv/bin/python" -m pip install --upgrade-strategy only-if-needed -r "${SCRIPT_DIR}/requirements.txt"

set +u
source /opt/ros/humble/setup.bash
source "${SCRIPT_DIR}/.venv/bin/activate"
set -u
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
import yaml
print("Dependency import check passed.")
PY
