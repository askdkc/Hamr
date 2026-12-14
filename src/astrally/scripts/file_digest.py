"""Stream SHA-256 without depending on the OpenSSL build bundled with Blender."""

import ctypes
import hashlib
import sys
from functools import lru_cache
from pathlib import Path


class _SHA256Context(ctypes.Structure):
    # CC_SHA256_CTX from the macOS SDK's CommonCrypto/CommonDigest.h.
    _fields_ = [
        ("count", ctypes.c_uint32 * 2),
        ("hash", ctypes.c_uint32 * 8),
        ("wbuf", ctypes.c_uint32 * 16),
    ]


@lru_cache(maxsize=1)
def _common_crypto():
    if sys.platform != "darwin":
        return None
    try:
        lib = ctypes.CDLL("/usr/lib/libSystem.B.dylib")
        ctx = ctypes.POINTER(_SHA256Context)
        lib.CC_SHA256_Init.argtypes = [ctx]
        lib.CC_SHA256_Update.argtypes = [ctx, ctypes.c_void_p, ctypes.c_uint32]
        lib.CC_SHA256_Final.argtypes = [ctypes.c_void_p, ctx]
    except (AttributeError, OSError):
        return None
    return lib


def file_sha256(path):
    """Hash every byte, keeping scratch memory constant even for large scene files."""
    lib = _common_crypto()
    with Path(path).open("rb") as stream:
        if lib is None:
            fallback = hashlib.sha256()
            while block := stream.read(1 << 20):
                fallback.update(block)
            return fallback.hexdigest()
        ctx = _SHA256Context()
        if lib.CC_SHA256_Init(ctx) != 1:
            raise RuntimeError("Cannot initialize SHA-256")
        while block := stream.read(1 << 20):
            if lib.CC_SHA256_Update(ctx, block, len(block)) != 1:
                raise RuntimeError("Cannot update SHA-256")
        result = ctypes.create_string_buffer(32)
        if lib.CC_SHA256_Final(result, ctx) != 1:
            raise RuntimeError("Cannot finalize SHA-256")
        return result.raw.hex()
