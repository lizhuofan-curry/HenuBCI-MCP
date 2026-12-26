#!/bin/sh
set -eu
export HENUBCI_CALL_DIR="$PWD"
cd "$(dirname "$0")/.."
umask 077
if [ ! -x .venv/bin/python ]; then
  echo '未找到本目录的 Python 环境，请先运行 ./launchers/安装.command。' >&2
  exit 2
fi
exec .venv/bin/python -B henubci.py "$@"
