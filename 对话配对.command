#!/bin/sh
set -eu
umask 077
cd "$(dirname "$0")"
exec ./henubci.command pair --match
