#!/bin/sh
# Portable Python launcher for pragmatic-arch hooks and commands.
#
# Usage: run-python.sh <script.py> [args...]
#
# Picks the first interpreter that is Python >= 3.10, in this order:
#   1. $PRAGMATIC_ARCH_PYTHON (explicit override)
#   2. python3
#   3. python
# The chosen interpreter replaces this shell (exec), so its exit status, stdin and
# stdout pass through untouched and the script is never re-run after a failure.
# When no suitable interpreter exists the launcher exits 0 silently (fail-open: a
# missing Python must never block the user's tool calls); set PRAGMATIC_ARCH_DEBUG=1
# to see why on stderr.

is_supported() {
    "$1" -c 'import sys; sys.exit(0 if sys.version_info >= (3, 10) else 1)' \
        </dev/null >/dev/null 2>&1
}

for candidate in "${PRAGMATIC_ARCH_PYTHON:-}" python3 python; do
    [ -n "$candidate" ] || continue
    command -v "$candidate" >/dev/null 2>&1 || continue
    if is_supported "$candidate"; then
        exec "$candidate" "$@"
    fi
done

if [ "${PRAGMATIC_ARCH_DEBUG:-}" = "1" ]; then
    echo "pragmatic-arch: no Python >= 3.10 found (tried PRAGMATIC_ARCH_PYTHON, python3, python)" >&2
fi
exit 0
