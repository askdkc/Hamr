"""
Blender Bridge — Headless subprocess runner for Astrally.

Runs Blender in background mode, executes Python scripts,
captures stdout/stderr, and returns structured results.

The bridge never opens a GUI. It speaks to Blender through
the command line, like a völva speaking to the beyond.
"""

from __future__ import annotations

import logging
import os
import re
import shutil
import subprocess
import sys
import time
from pathlib import Path

logger = logging.getLogger("astrally.blender_bridge.runner")


# A wheel shares its directory with native packages built for the host Python.
# Expose only Astrally so Blender retains its own NumPy and other binary modules.
BLENDER_IMPORT = f"""
import importlib.util
import sys
if "astrally" not in sys.modules:
    spec = importlib.util.spec_from_file_location(
        "astrally", {str(Path(__file__).resolve().parents[1] / "__init__.py")!r}
    )
    package = importlib.util.module_from_spec(spec)
    sys.modules["astrally"] = package
    spec.loader.exec_module(package)
"""


def cycles_backend(device: str = "auto", env: dict[str, str] | None = None) -> str | None:
    """Choose the command-line override before Blender loads the Cycles add-on."""
    if device == "auto":
        device = (env or {}).get(
            "ASTRALLY_CYCLES_DEVICE", os.getenv("ASTRALLY_CYCLES_DEVICE", "auto")
        )
    if device == "auto":
        return "METAL" if sys.platform == "darwin" else None
    if device not in ("metal", "cpu"):
        raise ValueError(f"Unknown Cycles device {device!r}")
    return device.upper()


def require_blender_access() -> None:
    """Check the launching process, independent of any child environment overrides."""
    # Even CPU renders can initialize Cocoa through Blender's offscreen GPU context.
    # Arbitrary scripts can render without the caller setting render=True.
    if sys.platform == "darwin" and os.environ.get("CODEX_SANDBOX") == "seatbelt":
        raise PermissionError(
            "Blender was not started. The macOS Codex sandbox can block WindowServer "
            "and LaunchServices. Run this job outside the sandbox with approval "
            "(require_escalated), including for background CPU renders."
        )


def blender_worker(
    script: str | Path,
    *args: str,
    render: bool = False,
    device: str = "auto",
    env: dict[str, str] | None = None,
) -> list[str]:
    """Build the final Blender arguments, after any .blend file and before launch."""
    require_blender_access()
    backend = cycles_backend(device, env)
    if any(arg == "--cycles-device" or arg.startswith("--cycles-device=") for arg in args):
        raise ValueError("Set the Cycles device on the worker, not in its script arguments")
    flags = ["-E", "CYCLES"] if render else []
    if backend is None:
        return [*flags, "-P", str(script), "--", *args]
    # Cycles consumes its override during add-on initialization. Hide only that pair
    # from Python workers, including third-party scripts that unpack sys.argv.
    prepare = "import sys; i = sys.argv.index('--') + 1; del sys.argv[i:i+2]"
    if render:
        # Require the same backend in bpy. Never report a CPU fallback as Metal.
        prepare += f"; import os; os.environ['ASTRALLY_CYCLES_DEVICE'] = '{backend.lower()}'"
    return [
        *flags,
        "--python-expr",
        prepare,
        "-P",
        str(script),
        "--",
        "--cycles-device",
        backend,
        *args,
    ]


def verify_metal_traces(log: Path, renders: int) -> None:
    """Check Cycles --debug-cycles output before accepting a GPU-only job."""
    count = 0
    with log.open(errors="replace") as stream:
        for line in stream:
            if "Path tracing on:" not in line:
                continue
            if "[METAL_" not in line or "[CPU" in line:
                raise ValueError(f"Expected Metal-only path tracing in {log}: {line.strip()}")
            count += 1
    if count < renders:
        raise ValueError(f"Expected {renders} Cycles Metal traces in {log}, found {count}")


def resolve_blender(blender_path: str | Path | None = None) -> str:
    """Prefer explicit overrides, then PATH, then standard macOS app locations."""
    from astrally.blender_bridge.first_use import ask_before_blender

    ask_before_blender()
    override = blender_path or os.environ.get("BLENDER_PATH")
    if override:
        path = Path(override).expanduser()
        if path.suffix.lower() == ".app":
            return str(path / "Contents/MacOS/Blender")
        return os.path.expanduser(str(override))
    found = shutil.which("blender")
    if found:
        return found
    if sys.platform == "darwin":
        for root in (Path("/Applications"), Path.home() / "Applications"):
            binary = root / "Blender.app/Contents/MacOS/Blender"
            if os.access(binary, os.X_OK):
                return str(binary)
    return "blender"


class BlenderResult:
    """Structured result from a Blender subprocess run."""

    def __init__(
        self,
        exit_code: int,
        stdout: str,
        stderr: str,
        elapsed: float,
        output_files: list[str] | None = None,
    ) -> None:
        self.exit_code = exit_code
        self.stdout = stdout
        self.stderr = stderr
        self.elapsed = elapsed
        self.output_files = output_files or []

    @property
    def success(self) -> bool:
        return self.exit_code == 0

    def __repr__(self) -> str:
        status = "✓" if self.success else "✗"
        return f"BlenderResult({status} exit={self.exit_code} time={self.elapsed:.1f}s)"


def run_blender_script(
    script_path: str | Path,
    script_args: list[str] | None = None,
    blender_args: list[str] | None = None,
    timeout: int = 600,
    env: dict[str, str] | None = None,
    blender_path: str | Path | None = None,
    *,
    render: bool = False,
    cycles_device: str = "auto",
) -> BlenderResult:
    """
    Run a Python script inside headless Blender.

    Args:
        script_path: Path to the Python script to run inside Blender.
        script_args: Arguments to pass to the script (after --).
        blender_args: Additional Blender arguments (e.g., --addons).
        timeout: Maximum seconds to wait. Default 600 (10 minutes).
        env: Extra environment variables.
        render: Select Cycles after loading the scene for a render job.
        cycles_device: Explicit project choice, or auto for the platform default.

    Returns:
        BlenderResult with exit code, output, and timing.
    """
    script_path = Path(script_path)
    if not script_path.exists():
        raise FileNotFoundError(f"Blender script not found: {script_path}")

    executable = resolve_blender(blender_path or (env or {}).get("BLENDER_PATH"))
    try:
        worker = blender_worker(
            script_path, *(script_args or []), render=render, device=cycles_device, env=env
        )
    except PermissionError as exc:
        detail = str(exc)
        if not shutil.which(executable, path=(env or {}).get("PATH")):
            detail = f"Blender executable not found at {executable}. {detail}"
        return BlenderResult(exit_code=-2, stdout="", stderr=detail, elapsed=0.0)

    cmd = [
        executable,
        "--background",
        "--python-exit-code",
        "1",
        "--python-expr",
        BLENDER_IMPORT,
        *(blender_args or []),
        *worker,
    ]

    # Environment
    run_env = os.environ.copy()
    run_env["BLENDER_VRM_AUTOMATIC_LICENSE_CONFIRMATION"] = "true"
    if env:
        run_env.update(env)

    logger.info(f"Running Blender: {' '.join(cmd)}")
    start = time.time()

    try:
        result = subprocess.run(
            cmd,
            capture_output=True,
            text=True,
            timeout=timeout,
            env=run_env,
        )
        elapsed = time.time() - start
        return BlenderResult(
            exit_code=result.returncode,
            stdout=result.stdout,
            stderr=result.stderr,
            elapsed=elapsed,
        )
    except subprocess.TimeoutExpired:
        elapsed = time.time() - start
        logger.error(f"Blender timed out after {elapsed:.1f}s")
        return BlenderResult(
            exit_code=-1,
            stdout="",
            stderr=f"Process timed out after {timeout}s",
            elapsed=elapsed,
        )
    except Exception as e:
        elapsed = time.time() - start
        logger.error(f"Blender process failed: {e}")
        return BlenderResult(
            exit_code=-2,
            stdout="",
            stderr=str(e),
            elapsed=elapsed,
        )


def run_inline_script(
    python_code: str,
    timeout: int = 600,
    env: dict[str, str] | None = None,
    blender_path: str | Path | None = None,
) -> BlenderResult:
    """
    Run inline Python code inside headless Blender.

    Writes the code to a temporary file and runs it.
    Useful for quick operations that don't warrant a full script file.
    """
    import tempfile

    with tempfile.NamedTemporaryFile(mode="w", suffix=".py", delete=False, prefix="hamr_") as f:
        f.write(python_code)
        temp_path = f.name

    try:
        return run_blender_script(temp_path, timeout=timeout, env=env, blender_path=blender_path)
    finally:
        Path(temp_path).unlink(missing_ok=True)


def check_blender_available(blender_path: str | Path | None = None) -> bool:
    return get_blender_version(blender_path) is not None


def get_blender_version(blender_path: str | Path | None = None) -> str | None:
    try:
        result = subprocess.run(
            [resolve_blender(blender_path), "--version"],
            capture_output=True,
            text=True,
            timeout=10,
        )
    except (OSError, subprocess.TimeoutExpired):
        return None
    match = re.search(r"(?m)^Blender (\d+\.\d+(?:\.\d+)?)", result.stdout)
    return match[1] if result.returncode == 0 and match else None
