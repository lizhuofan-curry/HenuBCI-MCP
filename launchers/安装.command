#!/bin/sh
# Local setup only. Never write credentials or client settings.
set -eu
umask 077
cd "$(dirname "$0")/.."
if ! command -v uv >/dev/null 2>&1; then
  echo '未找到 uv，请先安装 uv 并检查 PATH。' >&2
  exit 2
fi
if [ -L .venv ] || [ -S .personal.sock ] || [ -S .approval.sock ]; then
  echo '请在独立目录安装。请勿使用链接的环境或仍有登录连接的目录。' >&2
  exit 2
fi
if [ ! -f uv.lock ] || [ ! -f service.py ] || [ ! -f pyproject.toml ]; then
  echo '源码包不完整，请核对 ZIP 和 SHA-256。' >&2
  exit 2
fi
wheel=
mode=check
case "$#:${1-}" in
  1:--desktop) set -- --extra desktop ;;
  2:--desktop)
    case "$2" in
      /*.whl) wheel="$2"; export UV_OFFLINE=1; set -- --extra desktop --no-install-package pyside6-essentials ;;
      *) echo '请提供本地 PySide6-Essentials wheel 的绝对路径。' >&2; exit 2 ;;
    esac ;;
  0:) set -- ;;
  *) echo '用法 ./launchers/安装.command [--desktop [本机安装包绝对路径]]' >&2; exit 2 ;;
esac
chmod 700 .
unset UV_PROJECT UV_WORKING_DIRECTORY VIRTUAL_ENV
export UV_PROJECT_ENVIRONMENT="$PWD/.venv"
if [ -d .venv ]; then
  echo '保留已有虚拟环境，只检查锁定依赖。需要更新时请另解压到空目录。'
  uv sync --locked --no-install-project --check --inexact "$@" || exit 2
else
  mode=install
  uv sync --locked --no-install-project --python 3.12 "$@" || { echo '安装失败，请检查网络、Python 与 uv 缓存。' >&2; exit 2; }
fi
if [ -n "$wheel" ]; then
  .venv/bin/python -IB tools/desktop_wheel.py "$mode" "$wheel"
fi
.venv/bin/python -B tools/console.py --demo --diagnose
./launchers/henubci.command --demo meeting --members 2 --minutes 90 --json
echo '离线自检通过。以下为模拟模式配置示例，未修改客户端。'
./launchers/henubci.command --demo config --profile daily --format toml
