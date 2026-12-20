#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")"
stage=$(mktemp -d)
trap 'rm -rf "$stage"' EXIT
sources=()
if [[ -n "${WHEELHOUSE:-}" ]]; then
  sources=(--offline --no-index --find-links "$WHEELHOUSE")
fi
uv pip install ${sources[@]+"${sources[@]}"} --target "$stage/deps" --link-mode copy \
  --python-version 3.12 --python-platform x86_64-manylinux_2_28 --only-binary :all: \
  --require-hashes -r requirements-linux-amd64.txt
cp Dockerfile app.py claude.py claude_auth.py __init__.py index.html "$stage/"
chmod -R a+rX "$stage"
docker build --platform linux/amd64 --pull=false -t "${1:-henubci-mobile:local}" "$stage"
