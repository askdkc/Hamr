"""Deterministic ZIP32 NPZ for bounded per-frame buffers. Optional ISA-L deflate."""

import io
import struct

import numpy as np


def archive(path, **arrays):
    try:
        from isal import isal_zlib
    except ImportError as exc:
        raise ValueError("Install astrally[fast-export] for --fast-export") from exc

    # zipfile does not expose a custom deflater. Write standard local headers,
    # central directory and EOCD without patching its process-wide compressor.
    directory = bytearray()
    with path.open("xb") as stream:
        for name, value in arrays.items():
            with io.BytesIO() as entry:
                np.lib.format.write_array(entry, np.asarray(value), allow_pickle=False)
                with entry.getbuffer() as raw:
                    if len(raw) >= 2**31:
                        raise ValueError("Frame entry exceeds ZIP32 limit")
                    compressed = isal_zlib.compress(raw, 0, -15)
                    crc = isal_zlib.crc32(raw)
                    size = len(raw)
            filename = (name + ".npy").encode("ascii")
            fields = struct.pack(
                "<5H3I2H", 20, 0, 8, 0, 33, crc, len(compressed), size, len(filename), 0
            )
            directory.extend(b"PK\x01\x02" + struct.pack("<H", 20) + fields)
            directory.extend(struct.pack("<3H2I", 0, 0, 0, 0, stream.tell()) + filename)
            stream.write(b"PK\x03\x04" + fields + filename)
            stream.write(compressed)
        offset = stream.tell()
        stream.write(directory)
        stream.write(
            struct.pack(
                "<4s4H2IH", b"PK\x05\x06", 0, 0, len(arrays), len(arrays), len(directory), offset, 0
            )
        )
