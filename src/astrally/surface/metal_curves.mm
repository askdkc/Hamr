// Native Apple Metal hardware ray traversal of round curve primitives.
// No triangle geometry and no alternate renderer.
#import <Foundation/Foundation.h>
#import <Metal/Metal.h>
#include <algorithm>
#include <cmath>
#include <cstdint>
#include <cstdio>
#include <cstring>
#include <stdexcept>

struct Camera {
    float centerHalfY[4], rightHalfX[4], frontDistance[4];
    uint32_t dimensions[2];
    uint32_t coverageSamples, cubicBasis;
};
static_assert(sizeof(Camera) == 64);

struct Hair {
    float sigmaEta[4], roughTiltAspect[4], incidentPower[4], displayRoll[4];
    uint32_t flags[4];
};
static_assert(sizeof(Hair)==80);

static void require(bool ok, NSString* message, NSError* details = nil) {
    if (!ok) throw std::runtime_error(
        (details ? [NSString stringWithFormat:@"%@: %@", message, details.localizedDescription]
                 : message).UTF8String);
}
static NSString* arg(char** argv, int i) { return [NSString stringWithUTF8String:argv[i]]; }

static double elapsed(id<MTLCommandBuffer> command) {
    double ms = 1000 * (command.GPUEndTime-command.GPUStartTime);
    return std::isfinite(ms) && ms >= 0 ? ms : 0;
}
int main(int argc, char** argv) {
    @autoreleasepool {
        try {
            require(argc == 5 || argc == 6 || argc == 9,
                    @"usage: metal-curves shader input rgba hit-ids [guide-follow|- [hair-config hdr bsdf-audit]]");
            if (@available(macOS 14.0, *)) {
                id<MTLDevice> gpu = MTLCreateSystemDefaultDevice();
                require(gpu != nil, @"Metal device unavailable in this environment");
                require(gpu.supportsRaytracing, @"Metal ray tracing is unavailable on this device");
                require([MTLAccelerationStructureCurveGeometryDescriptor class] != Nil,
                        @"Metal curve descriptor is not present");
                id<MTLCommandQueue> queue = [gpu newCommandQueue];
                require(queue != nil, @"Metal command queue unavailable");

                NSError* err = nil;
                Hair hair = {};
                if (argc==9) {
                    auto config = [NSData dataWithContentsOfFile:arg(argv,6)
                                   options:NSDataReadingMappedIfSafe error:&err];
                    require(config.length==sizeof(Hair),@"invalid native hair configuration",err);
                    memcpy(&hair,config.bytes,sizeof(Hair));
                    auto floats=reinterpret_cast<const float*>(&hair);
                    require(std::all_of(floats,floats+16,[](float x){return std::isfinite(x);}) &&
                            (hair.flags[0]==1 || hair.flags[0]==2) && hair.flags[1]>=1 && hair.flags[1]<=15 &&
                            hair.sigmaEta[3]>1.f && hair.roughTiltAspect[3]>0.f &&
                            ((hair.flags[2]<=1 && hair.flags[3]==0) ||
                             ((hair.flags[2]==2 || hair.flags[2]==3) && (hair.flags[3]==16 || hair.flags[3]==32 || hair.flags[3]==64))),
                            @"invalid native hair parameters");
                }
                NSData* input = [NSData dataWithContentsOfFile:arg(argv,2)
                                  options:NSDataReadingMappedIfSafe error:&err];
                require(input.length >= 80, @"short native curve packet", err);
                auto bytes = static_cast<const uint8_t*>(input.bytes);
                require(!memcmp(bytes, "ASTCV001", 8), @"invalid curve packet version");
                uint32_t numPoints, numSegments;
                memcpy(&numPoints, bytes+8, 4); memcpy(&numSegments, bytes+12, 4);
                Camera camera;
                memcpy(&camera, bytes+16, sizeof(camera));
                unsigned width = camera.dimensions[0], height = camera.dimensions[1];
                auto samples = camera.coverageSamples ? camera.coverageSamples : 1u;
                require(camera.cubicBasis <= 1, @"unknown curve basis");
                const size_t depth = hair.flags[2]==3 ? 4u : 1u;
                require(hair.flags[2]<2 || size_t(width)*height*samples*hair.flags[3]*depth<=134217728,
                        @"inter-fibre ray budget exceeded");
                const uint32_t controls = camera.cubicBasis ? 4u : 2u;
                require((samples == 1 || samples == 4 || samples == 16) &&
                        size_t(width)*height*samples <= 16777216, @"invalid Metal coverage budget");
                require(width>=64 && width<=2048 && height>=64 && height<=2048 &&
                        numPoints>=controls && numPoints<=1000000 &&
                        numSegments>=1 && numSegments<numPoints &&
                        input.length==80+size_t(numPoints)*16+size_t(numSegments)*8,
                        @"native curve packet length or bounds do not match");
                auto positions = reinterpret_cast<const float*>(bytes+80);
                auto radii = reinterpret_cast<const float*>(bytes+80+size_t(numPoints)*12);
                auto indices = reinterpret_cast<const uint32_t*>(bytes+80+size_t(numPoints)*16);
                auto ids = indices+numSegments;
                for (unsigned i=0; i<numPoints; ++i) {
                    require(std::isfinite(radii[i]) && radii[i]>=0 &&
                            std::all_of(positions+3*i, positions+3*i+3,
                                        [](float x){return std::isfinite(x);}),
                            @"invalid curve position or radius");
                }
                for (unsigned i=0; i<numSegments; ++i)
                    require(indices[i]<=numPoints-controls && ids[i]!=UINT32_MAX, @"invalid segment start or strand ID");

                NSString* text = [NSString stringWithContentsOfFile:arg(argv,1)
                                  encoding:NSUTF8StringEncoding error:&err];
                require(text != nil, @"read the built-in curve shader", err);
                MTLCompileOptions* options = [MTLCompileOptions new];
                options.languageVersion = MTLLanguageVersion3_1;
                id<MTLLibrary> lib = [gpu newLibraryWithSource:text options:options error:&err];
                require(lib != nil, @"Metal 3.1 curve shader cannot compile on this device", err);
                id<MTLFunction> shader = [lib newFunctionWithName:@"astrally_curve_rt"];
                require(shader != nil, @"native curve kernel not found");
                id<MTLComputePipelineState> pipeline = [gpu newComputePipelineStateWithFunction:shader error:&err];
                require(pipeline != nil, @"Metal curve pipeline is unsupported", err);

                auto buffer = [&](const void* values, size_t size) {
                    auto b = [gpu newBufferWithBytes:values length:size options:MTLResourceStorageModeShared];
                    require(b != nil, @"Metal curve input allocation failed");
                    return b;
                };
                id<MTLBuffer> pb = nil;
                NSDictionary* motionProof = nil;
                if (argc >= 6 && strcmp(argv[5],"-") != 0) {
                    NSData* motion = [NSData dataWithContentsOfFile:arg(argv,5)
                                      options:NSDataReadingMappedIfSafe error:&err];
                    require(motion.length >= 16, @"short guide-follow packet", err);
                    auto mb = static_cast<const uint8_t*>(motion.bytes);
                    require(!memcmp(mb, "ASTMV001", 8), @"invalid guide-follow packet version");
                    uint32_t nGuides, nOut;
                    memcpy(&nGuides, mb+8, 4); memcpy(&nOut, mb+12, 4);
                    require(nGuides >= 2 && nGuides <= 1000000 && nOut == numPoints &&
                            motion.length == 16+size_t(nGuides)*12+size_t(nOut)*16,
                            @"guide-follow packet length or bounds do not match");
                    auto guideData = reinterpret_cast<const float*>(mb+16);
                    auto offsetData = guideData+size_t(nGuides)*3;
                    auto pointParent = reinterpret_cast<const uint32_t*>(offsetData+size_t(nOut)*3);
                    require(std::all_of(pointParent, pointParent+nOut,
                                        [nGuides](uint32_t x){return x<nGuides;}),
                            @"guide index is outside the point buffer");
                    for (auto f=guideData; f<offsetData+size_t(nOut)*3; ++f)
                        require(std::isfinite(*f), @"non-finite guide-follow input");
                    id<MTLFunction> follow = [lib newFunctionWithName:@"astrally_follow_guide"];
                    require(follow != nil, @"native guide-follow kernel not found");
                    auto followPipeline = [gpu newComputePipelineStateWithFunction:follow error:&err];
                    require(followPipeline != nil, @"Metal guide-follow pipeline is unsupported", err);
                    auto guided = buffer(guideData,size_t(nGuides)*12);
                    auto offsets = buffer(offsetData,size_t(nOut)*12);
                    auto parents = buffer(pointParent,size_t(nOut)*4);
                    pb = [gpu newBufferWithLength:size_t(nOut)*12 options:MTLResourceStorageModeShared];
                    auto deformation = [queue commandBuffer];
                    auto ce = [deformation computeCommandEncoder];
                    require(pb && ce, @"Metal guide-follow buffer allocation failed");
                    [ce setComputePipelineState:followPipeline];
                    [ce setBuffer:guided offset:0 atIndex:0]; [ce setBuffer:offsets offset:0 atIndex:1];
                    [ce setBuffer:parents offset:0 atIndex:2]; [ce setBuffer:pb offset:0 atIndex:3];
                    [ce setBytes:&nOut length:sizeof(nOut) atIndex:4];
                    [ce dispatchThreads:MTLSizeMake(nOut,1,1) threadsPerThreadgroup:MTLSizeMake(64,1,1)];
                    [ce endEncoding]; [deformation commit]; [deformation waitUntilCompleted];
                    require(deformation.status == MTLCommandBufferStatusCompleted,
                            @"GPU guide-follow command failed", deformation.error);
                    auto actual = static_cast<const float*>(pb.contents);
                    double maxError = 0;
                    for (size_t i=0; i<size_t(nOut)*3; ++i) {
                        double reference = positions[i];
                        double error = std::abs(double(actual[i])-reference);
                        require(std::isfinite(error) && error <= 2e-7*std::max(1.0,std::abs(reference)),
                                @"GPU guide-follow diverges from independent CPU motion check");
                        maxError = std::max(maxError,error);
                    }
                    motionProof = @{@"method":@"parent-guide plus authored rest offset",
                                    @"control_points":@(nOut), @"guide_control_points":@(nGuides),
                                    @"max_abs_error_m":@(maxError), @"gpu_ms":@(elapsed(deformation)),
                                    @"feeds_curve_acceleration_structure":@YES};
                } else {
                    pb = buffer(positions, size_t(numPoints)*12);
                }
                id<MTLBuffer> rb = buffer(radii, size_t(numPoints)*4);
                id<MTLBuffer> ib = buffer(indices, size_t(numSegments)*4);
                id<MTLBuffer> sb = buffer(ids, size_t(numSegments)*4);
                MTLAccelerationStructureCurveGeometryDescriptor* g =
                    [MTLAccelerationStructureCurveGeometryDescriptor descriptor];
                g.controlPointBuffer = pb; g.controlPointCount = numPoints;
                g.controlPointStride = 12; g.controlPointFormat = MTLAttributeFormatFloat3;
                g.radiusBuffer = rb; g.radiusStride = 4; g.radiusFormat = MTLAttributeFormatFloat;
                g.indexBuffer = ib; g.indexType = MTLIndexTypeUInt32;
                g.segmentCount = numSegments; g.segmentControlPointCount = controls;
                g.curveType = MTLCurveTypeRound; g.curveBasis = camera.cubicBasis ? MTLCurveBasisCatmullRom : MTLCurveBasisLinear;
                g.curveEndCaps = MTLCurveEndCapsSphere;
                g.opaque = YES;

                auto d = [MTLPrimitiveAccelerationStructureDescriptor descriptor];
                d.geometryDescriptors = @[g];
                auto sizes = [gpu accelerationStructureSizesWithDescriptor:d];
                require(sizes.accelerationStructureSize > 0, @"Metal device did not size the curve acceleration structure");
                id<MTLAccelerationStructure> scene =
                    [gpu newAccelerationStructureWithSize:sizes.accelerationStructureSize];
                id<MTLBuffer> scratch = [gpu newBufferWithLength:std::max<NSUInteger>(1,sizes.buildScratchBufferSize)
                                        options:MTLResourceStorageModePrivate];
                require(scene && scratch, @"Metal curve acceleration allocation failed");

                id<MTLCommandBuffer> build = [queue commandBuffer];
                id<MTLAccelerationStructureCommandEncoder> acceleration = [build accelerationStructureCommandEncoder];
                require(acceleration != nil, @"Metal acceleration structure encoder unavailable");
                [acceleration buildAccelerationStructure:scene descriptor:d scratchBuffer:scratch scratchBufferOffset:0];
                [acceleration endEncoding];
                [build commit]; [build waitUntilCompleted];
                require(build.status == MTLCommandBufferStatusCompleted,
                        @"the device could not build a true curve acceleration structure", build.error);

                const size_t byteCount = size_t(width)*height*4;
                auto color = [gpu newBufferWithLength:byteCount options:MTLResourceStorageModeShared];
                auto visibility = [gpu newBufferWithLength:byteCount options:MTLResourceStorageModeShared];
                const size_t hdrSize = hair.flags[0] ? byteCount*4 : 16;
                auto hdr = [gpu newBufferWithLength:hdrSize options:MTLResourceStorageModeShared];
                id<MTLCommandBuffer> command = [queue commandBuffer];
                id<MTLComputeCommandEncoder> encoder = [command computeCommandEncoder];
                require(color && visibility && hdr && encoder, @"Metal curve output allocation failed");
                [encoder setComputePipelineState:pipeline];
                [encoder setAccelerationStructure:scene atBufferIndex:0];
                [encoder setBuffer:pb offset:0 atIndex:1]; [encoder setBuffer:ib offset:0 atIndex:2];
                [encoder setBuffer:sb offset:0 atIndex:3]; [encoder setBuffer:color offset:0 atIndex:4];
                [encoder setBuffer:visibility offset:0 atIndex:5];
                [encoder setBytes:&camera length:sizeof(Camera) atIndex:6];
                [encoder setBuffer:rb offset:0 atIndex:7];
                [encoder setBytes:&hair length:sizeof(Hair) atIndex:8];
                [encoder setBuffer:hdr offset:0 atIndex:9];
                [encoder dispatchThreads:MTLSizeMake(width,height,1) threadsPerThreadgroup:MTLSizeMake(8,8,1)];
                [encoder endEncoding]; [command commit]; [command waitUntilCompleted];
                require(command.status == MTLCommandBufferStatusCompleted,
                        @"the device could not intersect Metal curve primitives", command.error);

                NSData* colorData = [NSData dataWithBytesNoCopy:color.contents length:byteCount freeWhenDone:NO];
                NSData* idsData = [NSData dataWithBytesNoCopy:visibility.contents length:byteCount freeWhenDone:NO];
                require([colorData writeToFile:arg(argv,3) options:NSDataWritingWithoutOverwriting error:&err],
                        @"write native curve pixels", err);
                require([idsData writeToFile:arg(argv,4) options:NSDataWritingWithoutOverwriting error:&err],
                        @"write native curve hit IDs", err);
                NSMutableDictionary* evidence = [@{@"device":gpu.name, @"registry_id":@(gpu.registryID),
                                  @"primitive":(camera.cubicBasis ? @"round-catmull-rom-curve" : @"round-linear-curve"), @"triangles":@0,
                                  @"coverage_samples":@(samples),
                                  @"command_status":@"completed", @"control_points":@(numPoints),
                                  @"curve_segments":@(numSegments), @"build_gpu_ms":@(elapsed(build)),
                                  @"trace_gpu_ms":@(elapsed(command)),
                                  @"acceleration_structure_bytes":@(sizes.accelerationStructureSize),
                                  @"build_scratch_bytes":@(sizes.buildScratchBufferSize)} mutableCopy];
                if (motionProof) evidence[@"gpu_guide_follow"] = motionProof;
                if (hair.flags[0]) {
                    auto f32=[NSData dataWithBytesNoCopy:hdr.contents length:hdrSize freeWhenDone:NO];
                    require([f32 writeToFile:arg(argv,7) options:NSDataWritingWithoutOverwriting error:&err],
                            @"write linear radiance",err);
                    auto audit=[lib newFunctionWithName:@"astrally_bsdf_audit"];
                    require(audit != nil,@"native directional BSDF audit kernel unavailable");
                    auto ap=[gpu newComputePipelineStateWithFunction:audit error:&err];
                    require(ap != nil,@"native directional BSDF audit pipeline failed",err);
                    constexpr size_t bins=256*192*9, auditSize=bins*16;
                    auto stats=[gpu newBufferWithLength:auditSize options:MTLResourceStorageModeShared];
                    auto ca=[queue commandBuffer];
                    auto ea=[ca computeCommandEncoder];
                    require(stats && ea,@"native directional BSDF audit allocation failed");
                    [ea setComputePipelineState:ap];
                    [ea setBytes:&hair length:sizeof(Hair) atIndex:0];
                    [ea setBuffer:stats offset:0 atIndex:1];
                    [ea dispatchThreads:MTLSizeMake(bins,1,1) threadsPerThreadgroup:MTLSizeMake(64,1,1)];
                    [ea endEncoding]; [ca commit]; [ca waitUntilCompleted];
                    require(ca.status==MTLCommandBufferStatusCompleted,@"directional BSDF audit failed",ca.error);
                    auto d32=[NSData dataWithBytesNoCopy:stats.contents length:auditSize freeWhenDone:NO];
                    require([d32 writeToFile:arg(argv,8) options:NSDataWritingWithoutOverwriting error:&err],
                            @"write directional BSDF audit",err);
                    evidence[@"transport_mode"] = @(hair.flags[2]);
                    if (hair.flags[2]==3) evidence[@"max_inter_fibre_bounces"] = @(depth);
                    evidence[@"sphere_rays_per_primary_hit"] = @(hair.flags[3]);
                    evidence[@"hair_model"]=(hair.flags[0]==1 ? @"chiang-direct" : @"huang-inspired-direct");
                    evidence[@"bsdf_audit_gpu_ms"]=@(elapsed(ca));
                }
                auto report = [NSJSONSerialization dataWithJSONObject:evidence options:0 error:&err];
                require(report != nil, @"encode native curve evidence", err);
                fwrite(report.bytes, 1, report.length, stdout); fputc('\n', stdout);
                return 0;
            }
            require(false, @"this OS does not expose the Metal curve acceleration structure API");
        } catch(const std::exception& e) {
            fprintf(stderr,"%s\n",e.what()); return 1;
        }
    }
}
