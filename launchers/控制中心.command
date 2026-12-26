#!/bin/zsh
set -eu
cd "${0:A:h}/.."
umask 077
chmod 700 .
if [[ ! -x .venv/bin/python ]]; then
    echo '首次使用需安装依赖。需要 uv 和 Python 3.11 或更高版本。'
    read -r "answer?输入 YES 后按锁文件安装，回车取消："
    [[ "$answer" == YES ]] || exit 0
    export PATH="$HOME/.local/bin:/opt/homebrew/bin:/usr/local/bin:$PATH"
    if ! command -v uv >/dev/null || ! uv sync --locked; then
        echo '安装未完成，请检查 uv 和网络。详见 README.md。'
        read -r "?回车关闭"
        exit 1
    fi
fi
exec .venv/bin/python control_center.py "$@"
