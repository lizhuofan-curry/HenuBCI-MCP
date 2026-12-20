#!/bin/sh
set -eu
export HENUBCI_CALL_DIR="$PWD"
cd "$(dirname "$0")"
umask 077
exec .venv/bin/python -B henubci.py "$@"
