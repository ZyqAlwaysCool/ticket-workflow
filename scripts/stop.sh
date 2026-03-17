#!/usr/bin/env bash
set -euo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
PID_DIR="${ROOT_DIR}/scripts/.pids"

is_running() {
  local pid="$1"
  if [[ -z "${pid}" ]]; then
    return 1
  fi
  kill -0 "${pid}" 2>/dev/null
}

is_expected_process() {
  local name="$1"
  local pid="$2"
  local cmd
  cmd="$(ps -p "${pid}" -o command= 2>/dev/null || true)"
  case "${name}" in
    api)
      [[ "${cmd}" == *"uv run main.py"* || "${cmd}" == *"main.py"* ]]
      ;;
    worker)
      [[ "${cmd}" == *"uv run worker_main.py"* || "${cmd}" == *"worker_main.py"* ]]
      ;;
    *)
      return 1
      ;;
  esac
}

stop_process() {
  local name="$1"
  local pid_file="${PID_DIR}/${name}.pid"

  if [[ ! -f "${pid_file}" ]]; then
    echo "${name} not running (pid file not found)."
    return 0
  fi

  local pid
  pid="$(cat "${pid_file}")"
  if ! is_running "${pid}"; then
    rm -f "${pid_file}"
    echo "${name} not running (stale pid ${pid})."
    return 0
  fi

  if ! is_expected_process "${name}" "${pid}"; then
    rm -f "${pid_file}"
    echo "${name} pid ${pid} does not match expected command. skipped."
    return 0
  fi

  echo "Stopping ${name} (pid=${pid})..."
  kill "${pid}" 2>/dev/null || true

  local retries=10
  while is_running "${pid}" && [[ "${retries}" -gt 0 ]]; do
    sleep 1
    retries=$((retries - 1))
  done

  if is_running "${pid}"; then
    echo "${name} did not stop gracefully. sending SIGKILL."
    kill -9 "${pid}" 2>/dev/null || true
  fi

  rm -f "${pid_file}"
  echo "${name} stopped."
}

stop_process "worker"
stop_process "api"
