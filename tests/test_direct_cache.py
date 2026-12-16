from pathlib import Path
from types import SimpleNamespace

from astrally.direct import host_cache


def test_compile_cache_hits_invalidations_and_private_fallback(tmp_path, monkeypatch):
    builds = []
    cache = tmp_path / "metal"
    monkeypatch.setenv("ASTRALLY_METAL_HOME", str(cache))
    monkeypatch.setattr(host_cache, "__file__", str(tmp_path / "host_cache.py"))
    source = tmp_path / "character.mm"
    source.write_text("first")
    original_stat = Path.stat

    def stat(path, **kwargs):
        if str(path) == "/usr/bin/clang++":
            return SimpleNamespace(st_mtime_ns=1)
        return original_stat(path, **kwargs)

    def compile_host(args, **kwargs):
        builds.append(args)
        Path(args[-1]).write_bytes(source.read_bytes())
        return SimpleNamespace(returncode=0, stdout="", stderr="")

    monkeypatch.setattr(Path, "stat", stat)
    monkeypatch.setattr(host_cache.subprocess, "run", compile_host)
    with host_cache.compiled_host("character") as first:
        assert first.read_bytes() == b"first"
    with host_cache.compiled_host("character", tmp_path / "log") as hit:
        assert first == hit and len(builds) == 1
    first.write_bytes(b"corrupt")
    with host_cache.compiled_host("character") as rebuilt:
        assert rebuilt.read_bytes() == b"first" and len(builds) == 2
    source.write_text("second")
    with host_cache.compiled_host("character") as updated:
        assert updated != first and updated.read_bytes() == b"second"
    cache.chmod(0o777)
    with host_cache.compiled_host("character") as private:
        assert not private.is_relative_to(cache)
    assert not private.exists() and len(builds) == 4
