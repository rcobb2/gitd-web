#!/usr/bin/env bash
# Runs the tests: ./test.sh GITD_BINARY. Needs blood 0.0.25, git, python3.
set -eu
gitd=$(realpath "${1:?usage: ./test.sh GITD_BINARY}")
cd "$(dirname "$0")"
export BLOOD_TOOLCHAIN_AUTO=1
out=$(mktemp -d); trap 'rm -rf "$out"' EXIT
blood check
blood test
blood build -o "$out/gitd-web"
python3 -I tests/run.py "$out/gitd-web" "$gitd"
