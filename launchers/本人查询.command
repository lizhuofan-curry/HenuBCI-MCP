#!/bin/zsh
cd "${0:A:h}/.." || exit 1
[[ -S .personal.sock ]] && .venv/bin/python tools/console.py || echo '请先打开 launchers/登录.command 并保持运行'
read -r "?回车关闭"
