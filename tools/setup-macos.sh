#!/bin/sh
# Bootstrap the Apple silicon production tools from a source checkout.
set -eu
cd "$(dirname "$0")/.."

fail() {
    echo "setup-macos: $*" >&2
    exit 1
}

extras=no
use_brew=yes
for arg in "$@"; do
    case "$arg" in
        --extras) extras=yes ;;
        --skip-brew) use_brew=no ;;
        -h|--help)
            echo "Usage: tools/setup-macos.sh [--skip-brew] [--extras]"
            echo "  --skip-brew  Use tools and Blender already installed on this Mac"
            echo "  --extras     Also install ozz-animation, Three.js and SR-LUT"
            exit 0 ;;
        *) fail "Unknown option $arg. See --help." ;;
    esac
done

[ "$(uname -sm)" = "Darwin arm64" ] || fail "Run in a native Apple silicon terminal."
if [ -z "${DEVELOPER_DIR:-}" ] && [ -d /Applications/Xcode.app/Contents/Developer ]; then
    export DEVELOPER_DIR=/Applications/Xcode.app/Contents/Developer
fi
for tool in clang++ swift metal metallib; do
    xcrun --find "$tool" >/dev/null || fail "Install Xcode and its Metal Toolchain (missing $tool)."
done
if [ "$use_brew" = yes ]; then
    command -v brew >/dev/null || fail "Install Homebrew or use --skip-brew."
    if command -v codex >/dev/null; then
        export HOMEBREW_BUNDLE_CASK_SKIP="${HOMEBREW_BUNDLE_CASK_SKIP:-} codex"
    fi
    if command -v cargo >/dev/null && command -v rustc >/dev/null; then
        export HOMEBREW_BUNDLE_BREW_SKIP="${HOMEBREW_BUNDLE_BREW_SKIP:-} rust"
    fi
    if [ -n "${BLENDER_PATH:-}" ] || command -v blender >/dev/null ||
        [ -d /Applications/Blender.app ] || [ -d "$HOME/Applications/Blender.app" ]; then
        export HOMEBREW_BUNDLE_CASK_SKIP="${HOMEBREW_BUNDLE_CASK_SKIP:-} blender"
    fi
    if [ "$extras" = no ]; then
        export HOMEBREW_BUNDLE_BREW_SKIP="${HOMEBREW_BUNDLE_BREW_SKIP:-} node"
    fi
    brew bundle install --file=Brewfile --no-upgrade
    export PATH="$(brew --prefix)/bin:$PATH"
fi
for tool in git uv cmake ffmpeg ffprobe cargo rustc codex; do
    command -v "$tool" >/dev/null || fail "Missing $tool. See Brewfile."
done
if [ "$extras" = yes ]; then
    command -v npm >/dev/null || fail "Install Node.js with npm for --extras."
fi

# Never reset, pull or replace a developer's checkout on a rerun.
clone_fork() {
    if [ ! -e "$3" ]; then
        git clone -h 2>&1 | grep -q revision || fail "Use Homebrew Git with git clone --revision."
        git clone --depth 1 --revision="$2" "https://github.com/askdkc/$1.git" "$3"
    fi
    [ -d "$3/.git" ] && [ "$(git -C "$3" rev-parse HEAD)" = "$2" ] ||
        fail "Expected askdkc/$1 at $2 in $3. Move the existing directory aside and retry."
    changes=$(git -C "$3" status --porcelain --untracked-files=all)
    [ -z "$changes" ] || fail "Local changes in $3. Preserve them before retrying."
}

mkdir -p build
clone_fork sculta 5c9532661bc06e1f3b8e408913842601b3bd743a build/sculta
clone_fork opencv 7de5a69b0bd27b8b76d42f7582691cb972973a05 build/opencv-src
clone_fork rife-metal 5b57f56b36377d048f13ea1b4ed724a90c03feac build/rife-metal

if [ ! -e .venv ]; then
    uv venv --python 3.12 --relocatable .venv
else
    .venv/bin/python -c 'import platform, sys; sys.exit(platform.machine() != "arm64" or sys.version_info < (3, 10))' ||
        fail "Move the incompatible .venv aside and retry."
    # Refresh stale activation paths after moving a uv checkout.
    if grep -q '^uv =' .venv/pyvenv.cfg && ! grep -q '^relocatable = true' .venv/pyvenv.cfg; then
        uv venv --allow-existing --relocatable --python .venv/bin/python .venv
    fi
fi
uv pip install --python .venv/bin/python -e '.[mcp,mlx,motion]'
export PATH="$PWD/.venv/bin:$PATH"
cargo build --locked --release --manifest-path build/sculta/Cargo.toml \
    --target-dir build/sculta/target --bin sculta
install -m 755 build/sculta/target/release/sculta .venv/bin/sculta
astrally validate examples/minimal.yaml
python -c 'from astrally.mcp import create_server; from pathlib import Path; create_server(Path.cwd())'
tools/astrally-codex mcp get astrally
astrally direct probe

prefix=${OPENCV_PREFIX:-"$HOME/.local/astrally/opencv-metal"}
cmake -S build/opencv-src -B build/opencv-build \
    -DCMAKE_BUILD_TYPE=Release -DCMAKE_INSTALL_PREFIX="$prefix" \
    -DWITH_METAL=ON -DWITH_KLEIDICV=OFF -DBUILD_SHARED_LIBS=ON -DBUILD_LIST=core \
    -DBUILD_TESTS=OFF -DBUILD_PERF_TESTS=OFF -DBUILD_EXAMPLES=OFF
cmake --build build/opencv-build --parallel 6
cmake --install build/opencv-build
python -m astrally.production.opencv_accel --prefix "$prefix"

swift build --package-path build/rife-metal -c release --product rife-metal --disable-automatic-resolution
release=build/rife-metal/.build/release
bundle=RifeMetal_RifeMetalCore.bundle
install -m 755 "$release/rife-metal" .venv/bin/rife-metal
ditto "$release/$bundle" ".venv/bin/$bundle"
mkdir -p .venv/share/rife-metal
install -m 644 build/rife-metal/Sources/RifeMetal/Resources/rife-v4.25.rmw .venv/share/rife-metal/

# Exercise PATH and model discovery through the same CLI used for real shots.
check=$(mktemp -d "$PWD/build/rife-check.XXXXXX")
cp build/rife-metal/Tests/fixtures/frame_a.png "$check/frame-000000.png"
cp build/rife-metal/Tests/fixtures/frame_b.png "$check/frame-000002.png"
for backend in metal mlx; do
    astrally direct inbetween "$check" "$check/$backend" --fps 24 --backend "$backend"
done

if [ "$extras" = yes ]; then
    tools/build-ozz.sh
    npm install --prefix build/preview --ignore-scripts --no-audit --no-fund three@0.187.0
    astrally upscale setup
fi
astrally --json check-env --metal
# Make the project installation available in other folders without replacing another CLI.
bin="$HOME/.local/bin"
mkdir -p "$bin"
if [ ! -e "$bin/astrally" ] && [ ! -L "$bin/astrally" ]; then
    ln -s "$PWD/.venv/bin/astrally" "$bin/astrally"
elif [ ! "$bin/astrally" -ef "$PWD/.venv/bin/astrally" ]; then
    echo "Kept existing $bin/astrally. Use $PWD/.venv/bin/astrally for this build."
    exit 0
fi
case ":$PATH:" in
    *":$bin:"*) ;;
    *) echo 'Add this to your shell profile: export PATH="$HOME/.local/bin:$PATH"' ;;
esac
echo "Setup complete. Run astrally in your project folder."
