#!/bin/sh
set -eu
root="$(pwd)/build/ozz"
revision=744eb9d99f606eda849acb0b1204f7a3dc20bca1
mkdir -p "$root"
if [ ! -d "$root/src" ]; then
    git clone --depth 1 --branch 0.17.0 https://github.com/guillaumeblanc/ozz-animation.git "$root/src"
fi
if [ "$(git -C "$root/src" rev-parse HEAD)" != "$revision" ] || [ -n "$(git -C "$root/src" status --porcelain)" ]; then
    echo "Expected a clean ozz-animation 0.17.0 checkout" >&2
    exit 1
fi
cmake -S "$root/src" -B "$root/cmake" -DCMAKE_BUILD_TYPE=Release \
    -DCMAKE_INSTALL_PREFIX="$root/sdk" -Dozz_build_tools=OFF -Dozz_build_samples=OFF \
    -Dozz_build_howtos=OFF -Dozz_build_tests=OFF -Dozz_build_postfix=OFF
cmake --build "$root/cmake" --parallel 6
cmake --install "$root/cmake"
