#!/bin/zsh
set -eu
cd "${0:A:h}/.."
umask 077
chmod 700 .
export PATH="$HOME/.local/bin:/opt/homebrew/bin:/usr/local/bin:$PATH"
if ! .venv/bin/python -B -c 'import PySide6.QtWidgets, mcp' >/dev/null 2>&1; then
  echo '图形控制中心需要 uv、Python 3.11+ 和 PySide6。首次安装需下载 Qt。'
  read -r "reply?输入 YES 安装到当前目录，其他输入退出："
  [[ "$reply" = YES ]] || exit 0
  if ! uv sync --locked --extra desktop; then
    read -r "?依赖安装未完成。请检查网络及系统版本，回车关闭。"
    exit 1
  fi
fi
exec .venv/bin/python tools/desktop.py "$@"
