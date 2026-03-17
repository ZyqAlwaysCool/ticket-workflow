#!/usr/bin/env bash
set -euo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
PID_DIR="${ROOT_DIR}/scripts/.pids"
LOG_DIR="${ROOT_DIR}/logs"

mkdir -p "${PID_DIR}" "${LOG_DIR}"

if ! command -v uv >/dev/null 2>&1; then
  echo "uv is required but not found in PATH."
  exit 1
fi

is_running() {
  local pid="$1"
  if [[ -z "${pid}" ]]; then
    return 1
  fi
  kill -0 "${pid}" 2>/dev/null
}

start_process() {
  local name="$1"
  local cmd="$2"
  local pid_file="${PID_DIR}/${name}.pid"

  if [[ -f "${pid_file}" ]]; then
    local existing_pid
    existing_pid="$(cat "${pid_file}")"
    if is_running "${existing_pid}"; then
      echo "${name} already running. pid=${existing_pid}"
      return 0
    fi
    rm -f "${pid_file}"
  fi

  nohup bash -lc "cd \"${ROOT_DIR}\" && ${cmd}" &
  local pid="$!"
  echo "${pid}" >"${pid_file}"
  echo "${name} started. pid=${pid}"
}

start_process "api" "uv run main.py"
start_process "worker" "uv run worker_main.py"
