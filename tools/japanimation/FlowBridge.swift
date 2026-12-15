import Foundation
import CoreVideo
import Metal

private final class FieldSession {
    let graph: IFNetGraph
    let buffers: [CVPixelBuffer]
    let size: Int
    init(_ url: URL, _ side: Int) throws {
        size = side
        let context = try InferenceContext()
        let weights = try WeightStore(url: url)
        graph = try IFNetGraph(context: context, weights: weights, width: side, height: side)
        graph.fieldBuffer = context.device.makeBuffer(length: side*side*10, options: .storageModeShared)
        buffers = try (0..<3).map { _ in
            try PixelBufferConvert.makeOutputPixelBuffer(width: side, height: side)
        }
    }

    func upload(_ pointer: UnsafeRawPointer, _ index: Int) throws {
        let frame = buffers[index]
        guard CVPixelBufferLockBaseAddress(frame, []) == kCVReturnSuccess else {
            throw IFNetError.dimensionsMismatch
        }
        defer { CVPixelBufferUnlockBaseAddress(frame, []) }
        guard let dst = CVPixelBufferGetBaseAddress(frame) else { throw IFNetError.dimensionsMismatch }
        let pitch = CVPixelBufferGetBytesPerRow(frame)
        for y in 0..<size {
            memcpy(dst.advanced(by: y*pitch),pointer.advanced(by: y*size*4),size*4)
        }
    }
}

@_cdecl("field_open")
public func fieldOpen(_ path: UnsafePointer<CChar>, _ side: Int32) -> UnsafeMutableRawPointer? {
    do {
        let url = URL(fileURLWithPath: String(cString: path))
        let session = try FieldSession(url, Int(side))
        return Unmanaged.passRetained(session).toOpaque()
    } catch {
        FileHandle.standardError.write(Data("\(error)\n".utf8))
        return nil
    }
}

@_cdecl("field_close")
public func fieldClose(_ ptr: UnsafeMutableRawPointer) {
    Unmanaged<FieldSession>.fromOpaque(ptr).release()
}

@_cdecl("field_batch")
public func fieldBatch(_ ptr: UnsafeMutableRawPointer, _ left: UnsafeRawPointer,
                       _ right: UnsafeRawPointer, _ times: UnsafePointer<Float>,
                       _ count: Int32, _ output: UnsafeMutableRawPointer) -> Int32 {
    let session = Unmanaged<FieldSession>.fromOpaque(ptr).takeUnretainedValue()
    do {
        try autoreleasepool {
            try session.upload(left, 0)
            try session.upload(right, 1)
            let ts = Array(UnsafeBufferPointer(start: times, count: Int(count)))
            session.graph.destinationFields = output
            defer { session.graph.destinationFields = nil }
            try session.graph.runPair(previous: session.buffers[0], current: session.buffers[1],
                timesteps: ts, outputs: Array(repeating: session.buffers[2], count: ts.count))
        }
        return 0
    } catch {
        FileHandle.standardError.write(Data("\(error)\n".utf8))
        return 1
    }
}
