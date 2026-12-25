#!/bin/sh
set -eu

if [ "$#" -ne 2 ] || { [ "$1" != prepare ] && [ "$1" != check ]; }; then
    echo "usage: sh $0 prepare|check WORKDIR" >&2
    exit 2
fi
src=$(cd "$(dirname "$0")" && pwd)
cd "$2"
export HOME="$PWD" TMPDIR="$PWD" BUN_INSTALL_CACHE_DIR="$PWD/cache"

version=$(bun --version)
if [ "$version" != 1.4.5 ]; then
    echo "expected Bun 1.4.5, got $version" >&2
    exit 1
fi
if [ "$1" = prepare ]; then
    cp -n "$src/package.json" "$src/bun.lock" .
fi

if ! cmp -s "$src/package.json" package.json || ! cmp -s "$src/bun.lock" bun.lock; then
    echo 'missing or outdated Mermaid preparation; run prepare in a fresh directory' >&2
    exit 2
fi
if [ "$1" = prepare ]; then
    exec bun install --frozen-lockfile --ignore-scripts
fi
exec bun --no-install - < "$src/smoke.mjs"
