// swift tools/japanimation/probe_metalfx.swift
import Metal
import MetalFX

if #available(macOS 26.0, *), let device = MTLCreateSystemDefaultDevice() {
    print(device.name, "MetalFX frame interpolation supported:",
          MTLFXFrameInterpolatorDescriptor.supportsDevice(device))
} else {
    print("MetalFX frame interpolator or Metal device unavailable")
}
