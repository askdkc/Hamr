"""Lossless PNG with independent deflate blocks for large RGB plates."""

import struct
import zlib
from concurrent.futures import ThreadPoolExecutor

import numpy as np

# Reuse worker threads across a batch. No threads start until the first RGB plate.
_POOL = ThreadPoolExecutor(max_workers=12, thread_name_prefix="upscale-png")


def _stripe(rows):
    # Filter zero. End on a byte boundary so the next stripe needs no dictionary.
    raw = np.empty((len(rows), rows.shape[1] * 3 + 1), dtype=np.uint8)
    raw[:, 0] = 0
    raw[:, 1:] = rows.reshape(len(rows), -1)
    stream = zlib.compressobj(1, wbits=-15)
    data = stream.compress(raw) + stream.flush(zlib.Z_SYNC_FLUSH)
    return data, zlib.adler32(raw), raw.size, zlib.crc32(data, zlib.crc32(b"IDAT"))


def write_rgb(file, pixels):
    def chunk(tag, data, crc=None):
        file.write(struct.pack(">I", len(data)))
        file.write(tag)
        file.write(data)
        if crc is None:
            crc = zlib.crc32(data, zlib.crc32(tag))
        file.write(struct.pack(">I", crc))

    h, w, _ = pixels.shape
    file.write(b"\x89PNG\r\n\x1a\n")
    chunk(b"IHDR", struct.pack(">IIBBBBB", w, h, 8, 2, 0, 0, 0))
    chunk(b"IDAT", b"\x78\x01")
    a, b = 1, 0
    stripes = min(h, 32, 1 + pixels.nbytes // 524288)
    for data, checksum, size, crc in _POOL.map(_stripe, np.array_split(pixels, stripes)):
        chunk(b"IDAT", data, crc)
        # Combine Adler-32 across the concatenated scanlines.
        b = (b + (checksum >> 16) + size * (a - 1)) % 65521
        a = (a + (checksum & 65535) - 1) % 65521
    chunk(b"IDAT", b"\x03\x00" + struct.pack(">I", b << 16 | a))
    chunk(b"IEND", b"")
