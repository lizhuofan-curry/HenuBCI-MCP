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
for part in queries tasks schedule attachments; do
  mkdir -p "$stage/henubci_mcp/$part"
  cp ../henubci_mcp/"$part"/*.py "$stage/henubci_mcp/$part/"
done
cp ../henubci_mcp/{__init__,remote_catalog,guides}.py "$stage/henubci_mcp/"
cp ../service.py "$stage/"
cp Dockerfile business.py chat.py grant_store.py app.py claude.py claude_auth.py oauth_views.py oauth_routes.py tool_catalog.py upstream.py gateway.py __init__.py index.html "$stage/"
if [[ "${DEV3_TRIAL_BUILD:-0}" = 1 ]]; then
  cp trial.py trial.html "$stage/"
  echo 'COPY trial.py trial.html /srv/mobile/' >> "$stage/Dockerfile"
fi
chmod -R a+rX "$stage"
docker build --platform linux/amd64 --pull=false -t "${1:-henubci-mobile:local}" "$stage"
