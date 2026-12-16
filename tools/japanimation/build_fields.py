"""Build a local field-only bridge from a trusted RifeMetalCore checkout (5b57f56)."""

import argparse
import subprocess
from pathlib import Path
from tempfile import TemporaryDirectory


def replace(text, before, after):
    if text.count(before) != 1:
        raise ValueError("Unsupported RifeMetalCore revision")
    return text.replace(before, after)


def build(root, output):
    core = root / "Sources/RifeMetalCore"
    if output.exists() or output.is_symlink():
        raise FileExistsError(output)
    with TemporaryDirectory() as work:
        temp = Path(work)
        sources = []
        for p in sorted(core.glob("*.swift")):
            s = p.read_text()
            if p.name == "BackwardWarpKernel.swift":
                if s.count("device.makeDefaultLibrary(bundle: Bundle.module)") != 2:
                    raise ValueError("Unexpected shader loader")
                s = s.replace(
                    "device.makeDefaultLibrary(bundle: Bundle.module)",
                    "device.makeLibrary(source: fieldShader, options: nil)",
                )
                s += (
                    '\nprivate let fieldShader = #"""\n'
                    + (core / "Shaders/BackwardWarp.metal").read_text()
                    + '\n"""#\n'
                )
            if p.name == "IFNetGraph.swift":
                s = replace(
                    s,
                    "public final class IFNetGraph {",
                    """public final class IFNetGraph {
    var fieldBuffer: MTLBuffer?
    var destinationFields: UnsafeMutableRawPointer?
""",
                )
                # Keep the original inference and batch ordering. Replace final RGB
                # synthesis with one readback of half4 offsets and half logits.
                start = s.index("                // 6. Full-res warp")
                end = s.index("                if verbose || profileStages", start)
                s = (
                    s[:start]
                    + """                let n = intW * intH
                guard let storage = fieldBuffer, let target = destinationFields,
                      let copy = mpsCB.commandBuffer.makeBlitCommandEncoder()
                else { throw IFNetError.textureAllocationFailed }
                copy.copy(from: finalFlowIntBuf, sourceOffset: 0, to: storage,
                          destinationOffset: 0, size: n*8)
                copy.copy(from: resolvedMaskBuf, sourceOffset: 0, to: storage,
                          destinationOffset: n*8, size: n*2)
                copy.endEncoding()
                let last = mpsCB.commandBuffer
                try complete(mpsCB)
                memcpy(target.advanced(by: outIdx*n*10),storage.contents(),n*10)
"""
                    + s[end:]
                )
            path = temp / p.name
            path.write_text(s)
            sources.append(path)
        subprocess.run(
            [
                "swiftc",
                "-O",
                "-package-name",
                "AstrallyFields",
                "-emit-library",
                "-module-cache-path",
                temp / "cache",
                *sources,
                Path(__file__).with_name("FlowBridge.swift"),
                "-o",
                output,
            ],
            check=True,
        )


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source", type=Path)
    parser.add_argument("out", type=Path)
    args = parser.parse_args()
    build(args.source, args.out)
