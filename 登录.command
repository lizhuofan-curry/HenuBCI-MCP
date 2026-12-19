#!/bin/zsh
cd "${0:A:h}" || exit 1
.venv/bin/python connect.py
read -r "?回车关闭"
