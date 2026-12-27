#!/bin/sh
set -eu
root=$(CDPATH= cd -P -- "$(dirname -- "$0")" && pwd)
python="$root/.venv/bin/python"
mode=""
if [ "${1:-}" = "--no-browser" ]; then mode=--no-browser; shift; fi
if [ ! -x "$python" ]; then
  echo '未找到本地虚拟环境 .venv，请先按 README.md 安装依赖：' >&2
  echo '  python3.12 -m venv .venv && .venv/bin/python -m pip install ".[compute]"' >&2
  exit 1
fi
project="${1:-}"
if [ -z "$project" ] && [ -f "$HOME/Shixing/first/night.json" ]; then
  project="$HOME/Shixing/first/night.json"
fi
if [ -z "$project" ]; then
  printf '请输入项目 JSON 路径（可拖入终端，或先按 README.md 执行 init 创建）：' >&2
  if ! IFS= read -r project; then
    exit 1
  fi
  project=$(printf '%s' "$project" | sed "s/^['\"]//; s/['\"]$//; s/^[[:space:]]*//; s/[[:space:]]*$//")
fi
if [ ! -f "$project" ]; then
  echo "未找到项目文件：$project" >&2
  echo '请先按 README.md 初始化项目，或传入已创建的项目 JSON 路径。' >&2
  exit 1
fi
echo '拾星灯箱仅在本机运行。请保留本窗口，结束时按 Control+C。'
exec "$python" -I -B -X utf8 -m shixing.adapters.start "$project" lightbox ${mode:+"$mode"}
