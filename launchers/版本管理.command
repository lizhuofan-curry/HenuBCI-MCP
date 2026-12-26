#!/bin/sh
set -eu
umask 077
root=$(cd "$(dirname "$0")/.." && pwd -P)
exec "$root/.venv/bin/python" -EsB "$root/tools/versions.py" "$@"
