#!/bin/sh
# Use the local checkout or download this file alone to clone Astrally first.
set -eu

use_brew=yes
for arg in "$@"; do
    case "$arg" in
        --extras) ;;
        --skip-brew) use_brew=no ;;
        -h|--help)
            echo "Usage: sh setup.sh [--extras] [--skip-brew]"
            echo "Install Astrally on Apple silicon. Outside the repo, clone into ./astrally."
            exit 0 ;;
        *) echo "Unknown option $arg. See --help." >&2; exit 1 ;;
    esac
done

if [ "$(uname -sm)" != "Darwin arm64" ]; then
    echo "Use a native Apple silicon terminal. See docs/Installation.md for the Python CLI." >&2
    exit 1
fi
if [ "$use_brew" = yes ] && ! command -v brew >/dev/null; then
    export PATH="/opt/homebrew/bin:$PATH"
    command -v brew >/dev/null || { echo "Install Homebrew first." >&2; exit 1; }
fi

root=$(cd "$(dirname "$0")" && pwd)
if [ ! -f "$root/tools/setup-macos.sh" ]; then
    if [ "$use_brew" = yes ] && ! command -v git >/dev/null; then
        brew install git
    fi
    root="$PWD/astrally"
    git clone https://github.com/askdkc/astrally.git "$root"
fi
exec "$root/tools/setup-macos.sh" "$@"
