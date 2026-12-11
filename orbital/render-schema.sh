#!/bin/sh
set -eu
port=${SHIM_PORT:-9623}
case "$port" in ''|*[!0-9]*) exit 2;; esac
test "$port" -ge 1
test "$port" -le 65535
sed "s/host\.docker\.internal:9623/host.docker.internal:$port/g" "$1"
