"""Cache only bundled, self-contained native builds. Shaders load on every invocation."""

from __future__ import annotations

import os
import platform
import shutil
import subprocess
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Literal

from astrally.movie.project import fingerprint, sha256


def _private_cache() -> Path | None:
    root = Path(os.environ.get("ASTRALLY_METAL_HOME", Path.home() / ".cache/astrally/metal"))
    cache = root / "direct"
    try:
        cache.mkdir(mode=0o700, parents=True, exist_ok=True)
        for path in (root, cache):
            info = path.lstat()
            if path.is_symlink() or info.st_uid != os.getuid() or info.st_mode & 0o022:
                return None
        if os.access(cache, os.W_OK):
            return cache
    except OSError:
        pass
    return None


@contextmanager
def compiled_host(
    name: Literal[
        "character", "host", "contact", "sakuga", "sakuga_flow", "fields", "fields_gpu", "school"
    ],
    log: Path | None = None,
) -> Iterator[Path]:
    if name not in (
        "character",
        "host",
        "contact",
        "sakuga",
        "sakuga_flow",
        "fields",
        "fields_gpu",
        "school",
    ):
        raise ValueError("unknown packaged host")
    source = Path(__file__).with_name(name + ".mm")
    flags = ["/usr/bin/clang++", "-std=c++20", "-O2", "-fobjc-arc"]
    for framework in ("Foundation", "Metal"):
        flags.extend(["-framework", framework])
    if name == "host":
        flags.extend(["-framework", "MetalPerformanceShaders"])
    if name in ("sakuga_flow", "fields_gpu", "school"):
        flags.append("-dynamiclib")
    if name in ("contact", "sakuga", "fields"):
        source = source.with_suffix(".cpp")
        compiler = shutil.which("c++")
        if compiler is None:
            raise RuntimeError("Native solver requires a C++ compiler")
        flags = [
            compiler,
            "-std=c++20" if name != "contact" else "-std=c++17",
            "-O3",
            "-ffp-contract=off",
            "-shared",
            "-fPIC",
        ]
    key = fingerprint(
        [
            name,
            sha256(source),
            flags,
            platform.machine(),
            platform.release(),
            Path(flags[0]).stat().st_mtime_ns,
            [os.getenv(v) for v in ("DEVELOPER_DIR", "SDKROOT", "MACOSX_DEPLOYMENT_TARGET")],
        ]
    )
    cache = _private_cache()
    entry = cache / key if cache else None
    if entry and entry.is_dir() and not entry.is_symlink():
        binary = entry / "draw"
        digest = entry / "sha256"
        if (
            binary.is_file()
            and not binary.is_symlink()
            and digest.is_file()
            and not digest.is_symlink()
            and digest.read_bytes() == sha256(binary).encode()
        ):
            if log:
                with log.open("x") as stream:
                    stream.write(f"Reused bundled host {key}\n")
            yield binary
            return
    with TemporaryDirectory(dir=cache, prefix="astrally-build-") as tmp:
        stage = Path(tmp) / "bundle"
        stage.mkdir(mode=0o700)
        binary = stage / "draw"
        result = subprocess.run(
            [*flags, str(source), "-o", str(binary)],
            capture_output=True,
            text=True,
            timeout=1200,
        )
        if log:
            with log.open("x") as stream:
                stream.write(result.stdout + result.stderr)
        if result.returncode:
            raise RuntimeError(result.stderr[-2000:] or "Native build failed")
        if entry and not entry.exists():
            (stage / "sha256").write_text(sha256(binary))
            try:
                stage.rename(entry)
            except OSError:
                # A concurrent build can win publication. Use our own binary.
                pass
            else:
                binary = entry / "draw"
        yield binary
