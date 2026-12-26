#!/bin/zsh
cd "${0:A:h}/../.." || exit 1
.venv/bin/python tools/console.py --demo
read -r "?回车关闭"
