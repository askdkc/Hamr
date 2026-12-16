"""Run the packaged control sampler from a source checkout."""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "src"))

from astrally.production.inbetween import Track, benchmark, main, native_function  # noqa: E402

__all__ = ["Track", "benchmark", "main", "native_function"]

if __name__ == "__main__":
    main()
