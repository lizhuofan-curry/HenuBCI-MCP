#!/bin/zsh
set -eu
cd "${0:A:h}"
cli=$(command -v codex || echo /Applications/ChatGPT.app/Contents/Resources/codex-cli/CodexCLI.app/Contents/MacOS/codex)
echo '1 模拟数据   2 本人查询   3 任务预览（查询结果可能发给所选模型）'
read -r "mode?请选择 1、2 或 3，回车取消："
case "$mode" in
  1) extra=',"--demo"';;
  2) [[ -S .personal.sock ]] || { echo '请先打开 登录.command'; exit 1; }; extra='';;
  3) [[ -S .personal.sock ]] || { echo '请先运行 ./控制中心.command --tasks 并登录'; exit 1; }; extra=',"--tasks"';;
  *) exit 0;;
esac
exec "$cli" --sandbox read-only -c "mcp_servers.henubci_local={command=\"$PWD/.venv/bin/python\",args=[\"$PWD/server.py\"$extra]}"
