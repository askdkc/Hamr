"""One reusable set of shared Metal buffers per concurrent R10 frame."""

import ctypes as ct
import subprocess
from hashlib import sha256
from pathlib import Path

import cv2 as cv
import numpy as np

HERE = Path(__file__).resolve().parent
P = ct.c_void_p
Int = ct.c_int


class Title(ct.Structure):
    _fields_ = [("pixels", P), ("amount", ct.c_float), ("mode", Int)]


def build(src, target):
    # Only the per-frame motion equations and seeded RNG come from fx.cpp.
    fx = (Path(src) / "fx.cpp").read_bytes()
    if sha256(fx).hexdigest() != "0f3741b090295ca8bc544f5afdac4ee38e5ac92d28fbb404d724fc03ca755ac1":
        raise ValueError("Revalidate the GPU effect schedule for this revision")
    motion = fx.decode().split("Film f{b,w,h};")[1].split("if(wash>0||fade<1)")[0]
    # Keep the native random sequence, trigonometry and colour curves. Emit
    # unplaced particles so Metal can evaluate positions and bin in draw order.
    before, rest = motion.split("float x=fmodf(", 1)
    fade = rest.split("float fade=", 1)[1].split("if((cut==13", 1)[0]
    tail = rest[rest.index(" float k=0;") :]
    tail = tail.replace("if(k>0){", "if(k>0){ f.kind=2; f.vx=f.vy=f.scale=0;")
    tail = tail.replace("f.glow(X+x*r,Y+y*r,", "f.vx=x;f.vy=y;f.scale=r; f.glow(X,Y,")
    tail = tail.replace(
        "if(j%8==1)f.star(X+x*length*z,Y+y*length*z,",
        "f.vx=x*length;f.vy=y*length; f.scale=1; if(j%8==1)f.star(X,Y,",
    )
    tail = tail.replace("if(cut==20){", "f.kind=0; if(cut==20){")
    motion = (
        before
        + """
    float x=2650*rand()+3000, y=1420*rand()+1600;
    float fade="""
        + fade
        + """
    f.ambient(x,y,-velocity*speed,-velocity*(cut==11?229:55),sin(3*t+a),sin(a+4*t),
              r,dark?violet:(k%4==0?ice:gold),fade,p>.89);
    }
    """
        + tail
    )
    dest = Path(target).resolve().parent
    (dest / "choreography.inc").write_text(motion)

    subprocess.run(
        [
            "clang++",
            "-std=c++17",
            "-O3",
            "-dynamiclib",
            "-fobjc-arc",
            "-framework",
            "Metal",
            "-framework",
            "Foundation",
            "-I",
            str(src),
            "-I",
            str(dest),
            str(HERE / "backend.mm"),
            "-o",
            str(target),
        ],
        check=True,
    )


def setup(target):
    lib = ct.CDLL(str(target))
    for name, (result, args) in {
        "exportKey": (ct.c_size_t, [P, Int, Int, P]),
        "importKey": (P, [ct.c_char_p, ct.c_size_t, Int, Int]),
        "setup": (ct.c_char_p, [ct.c_char_p, P]),
        "process": (
            ct.c_bool,
            [
                P,
                Int,
                Int,
                ct.POINTER(P),
                P,
                P,
                ct.POINTER(Title),
                Int,
                Int,
            ],
        ),
        "makeCue": (P, [Int, Int, Int, Int, Int, P, P]),
        "releaseCue": (None, [P]),
        "stageLayer": (ct.c_bool, [P, Int, P, P, P, Int]),
        "allocateFrame": (P, [ct.POINTER(P)]),
        "freeFrame": (None, [P]),
    }.items():
        fn = getattr(lib, name)
        fn.restype = result
        fn.argtypes = args
    weights = np.zeros((8, 49), "f")
    for row, sigma in zip(weights, (6, 2.65, 3.8, 1.45, 1.1, 0.52, 6.8 / 3, 2.9), strict=True):
        count = round(8 * sigma + 1) | 1
        row[:count] = cv.getGaussianKernel(count, sigma, cv.CV_32F).ravel()
    source = b"\n".join(
        (HERE / name).read_bytes() for name in ("finish.metal", "filter.metal", "effects.metal")
    )
    device = lib.setup(source, weights.ctypes.data)
    if not device:
        raise RuntimeError("Metal initialization failed")
    return lib, device.decode()


class Frame:
    def __init__(self, lib):
        self.lib = lib
        addresses = (P * 3)()
        self.handle = lib.allocateFrame(addresses)
        if not self.handle:
            raise MemoryError("Metal buffer allocation failed")

        def array(i, dtype, channels):
            raw = (dtype * (1920 * 1080 * channels)).from_address(addresses[i])
            return np.ctypeslib.as_array(raw).reshape(1080, 1920, channels)

        self.image = array(0, ct.c_uint8, 3)
        self.sdr = array(1, ct.c_uint8, 3)
        self.pq = array(2, ct.c_uint16, 2).ravel()

    def __del__(self):
        if getattr(self, "handle", None):
            self.lib.freeFrame(self.handle)

    def layer(self, points, art, mask, index):
        # C17's background is one column narrower than the projection grid.
        if art.shape != (941, 1672, 3) and (mask is not None or art.shape != (941, 1671, 3)):
            raise ValueError(f"Invalid art dimensions {art.shape}")
        for a, shape, dtype in [
            (points, (80, 141, 3), np.float32),
            (art, art.shape, np.uint8),
            (mask, (941, 1672), np.uint8),
        ]:
            if a is None and shape == (941, 1672):
                continue
            if a.shape != shape or a.dtype != dtype or not a.flags.c_contiguous:
                raise ValueError(f"Expected contiguous {dtype} {shape}")
        if not self.lib.stageLayer(
            self.handle,
            index,
            points.ctypes.data,
            art.ctypes.data,
            mask.ctypes.data if mask is not None else None,
            art.shape[1],
        ):
            raise RuntimeError("Metal rasterization failed")

    def process(self, shot, offset, exr, cue, layers):
        dance = shot == 14 and offset < 120
        arrays = []
        for index in [2, 5, 4, 1, 0] if dance else [2]:
            part = exr.parts[index]
            pixels = part.channels[part.name()].pixels
            expected = (540, 960, 4 if index == 0 else 3) if dance else (324, 576, 3)
            if pixels.shape != expected or pixels.dtype != np.float16:
                raise ValueError(f"Unexpected EXR {index} {pixels.dtype} {pixels.shape}")
            arrays.append(np.ascontiguousarray(pixels))
        planes = (P * len(arrays))(*(a.ctypes.data for a in arrays))
        report = np.empty(4, "f")

        if not self.lib.process(
            self.handle,
            shot,
            offset,
            planes,
            report.ctypes.data,
            cue.handle,
            cue.labels,
            len(cue.labels),
            layers,
        ):
            raise RuntimeError("Metal processing failed")
        return report


class Cue:
    def __init__(self, lib, f, job, titles, blob=None):
        _, shot, offset, n, _, _ = job
        marker = -1
        layer = 0
        if shot in f.markers:
            x, y = f.markers[shot]
            marker = round(y * 79 / 315) * 141 + round(x / 4)
            layer = int(shot in (3, 4, 5, 7, 12, 15, 16, 18))
        self.lib = lib
        self.images = [t for t, _, _ in titles]
        if any(
            t.shape != (1080, 1920, 4) or t.dtype != np.uint8 or not t.flags.c_contiguous
            for t in self.images
        ):
            raise ValueError("Invalid title layer")
        self.labels = (Title * len(titles))(*(Title(t.ctypes.data, a, m) for t, a, m in titles))
        if blob is not None:
            self.handle = lib.importKey(blob, len(blob), shot, offset)
            if not self.handle:
                raise ValueError("Invalid motion record")
            return
        ink = None
        if shot in f.heads and shot != 11:
            im = f.inputs(shot)[0]
            if im.dtype != np.uint8 or im.shape != (941, 1672, 3) or not im.flags.c_contiguous:
                raise ValueError("Unexpected face cel")
            ink = im.ctypes.data
        self.handle = lib.makeCue(shot, offset, n, marker, layer, ink, f.face.act)
        if not self.handle:
            raise RuntimeError(f"Cannot prepare shot {shot} key {offset}")

    def __del__(self):
        if getattr(self, "handle", None):
            self.lib.releaseCue(self.handle)
