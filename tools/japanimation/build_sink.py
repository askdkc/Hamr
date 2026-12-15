"""Build a local streaming variant of the trusted Endroll studio compositor."""

import argparse
import subprocess
from pathlib import Path
from tempfile import TemporaryDirectory


def modify(src):
    def replace(old, new):
        nonlocal src
        if src.count(old) != 1:
            raise ValueError("Unexpected compositor source")
        src = src.replace(old, new)

    replace("struct Shot{", '#include "video_sink.h"\nstruct Shot{')
    replace(
        "auto result=make(W,H,true);Bytes out(4*W*H);",
        """if(filesystem::exists(task))return 7;
 filesystem::create_directories(task);
 VideoSink movie(task+"/video.mp4",fps);
 Bytes buffer(832*832*4);""",
    )
    replace(
        "cel=load(path);",
        """if(!cin.read(reinterpret_cast<char*>(buffer.data()),buffer.size()))return 9;
 cel=make(832,832);
 [cel replaceRegion:MTLRegionMake2D(0,0,832,832) mipmapLevel:0
     withBytes:buffer.data() bytesPerRow:832*4];""",
    )
    replace(
        "auto en=[cb computeCommandEncoder];",
        "auto result=movie.acquire(cb);auto en=[cb computeCommandEncoder];",
    )
    start = src.index("[cb waitUntilCompleted];")
    stop = src.index("  log<<f", start)
    src = src[:start] + "\n" + src[stop:]
    if not src.rstrip().endswith("}}"):
        raise ValueError("Unexpected entry point")
    return src.rstrip()[:-2] + "movie.finish();\n}}\n"


def build(studio, out):
    if out.exists():
        raise FileExistsError(out)
    with TemporaryDirectory() as temp:
        path = Path(temp) / "stream.mm"
        path.write_text(modify((studio / "trial.mm").read_text()))
        libs = [
            "Foundation",
            "Metal",
            "CoreText",
            "CoreVideo",
            "CoreMedia",
            "AVFoundation",
            "VideoToolbox",
        ]
        subprocess.run(
            [
                "clang++",
                "-std=c++20",
                "-O3",
                "-fobjc-arc",
                "-I",
                Path(__file__).resolve().parent,
                "-I/opt/homebrew/opt/libpng/include",
                "-L/opt/homebrew/opt/libpng/lib",
                "-lpng",
                *[arg for name in libs for arg in ("-framework", name)],
                path,
                "-o",
                out,
            ],
            check=True,
        )


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("studio", type=Path)
    parser.add_argument("out", type=Path)
    args = parser.parse_args()
    build(args.studio, args.out)
