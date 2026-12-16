// Endroll preview sink. Three outstanding Metal writes, ordered submission to
// the encoder. The IOSurface stays alive through the last GPU consumer.
#import <AVFoundation/AVFoundation.h>
#import <VideoToolbox/VideoToolbox.h>
#include <deque>
#include <chrono>
#include <thread>

struct VideoSink {
    struct Item {
        CVPixelBufferRef pixel;
        CVMetalTextureRef view;
        id<MTLCommandBuffer> command;
    };
    AVAssetWriter *writer;
    AVAssetWriterInput *input;
    AVAssetWriterInputPixelBufferAdaptor *adapter;
    CVMetalTextureCacheRef cache = nullptr;
    std::deque<Item> frames;
    int rate, submitted=0;
    double gpuSeconds=0;
    VideoSink(std::string path,int fps):rate(fps) {
        NSError* error=nil;
        auto url=[NSURL fileURLWithPath:[NSString stringWithUTF8String:path.c_str()]];
        writer=[[AVAssetWriter alloc] initWithURL:url fileType:AVFileTypeMPEG4 error:&error];
        NSDictionary *options=@{AVVideoCodecKey:AVVideoCodecTypeH264,
          AVVideoWidthKey:@(W),AVVideoHeightKey:@(H),
          AVVideoEncoderSpecificationKey:@{(__bridge NSString*)kVTVideoEncoderSpecification_RequireHardwareAcceleratedVideoEncoder:@YES},
          AVVideoCompressionPropertiesKey:@{AVVideoAverageBitRateKey:@24000000,
              AVVideoExpectedSourceFrameRateKey:@(fps),AVVideoAllowFrameReorderingKey:@NO}};
        input=[AVAssetWriterInput assetWriterInputWithMediaType:AVMediaTypeVideo outputSettings:options];
        input.mediaTimeScale=fps;
        NSDictionary *attrs=@{(__bridge NSString*)kCVPixelBufferMetalCompatibilityKey:@YES,
          (__bridge NSString*)kCVPixelBufferIOSurfacePropertiesKey:@{},
          (__bridge NSString*)kCVPixelBufferWidthKey:@(W),
          (__bridge NSString*)kCVPixelBufferHeightKey:@(H),
          (__bridge NSString*)kCVPixelBufferPixelFormatTypeKey:@(kCVPixelFormatType_32BGRA)};
        adapter=[AVAssetWriterInputPixelBufferAdaptor assetWriterInputPixelBufferAdaptorWithAssetWriterInput:input sourcePixelBufferAttributes:attrs];
        if(!writer || !adapter || ![writer canAddInput:input])fail();
        [writer addInput:input];
        if(![writer startWriting])fail();
        [writer startSessionAtSourceTime:kCMTimeZero];
        if(!adapter.pixelBufferPool || CVMetalTextureCacheCreate(nullptr,nullptr,dev,nullptr,&cache))fail();
    }
    [[noreturn]] void fail(){
        NSLog(@"Video output failed: %@",writer.error); exit(8);
    }
    void flush(){
        auto item=frames.front();
        frames.pop_front();
        [item.command waitUntilCompleted];
        if (item.command.status!=MTLCommandBufferStatusCompleted)fail();
        gpuSeconds+=item.command.GPUEndTime-item.command.GPUStartTime;
        for(int i=0;!input.readyForMoreMediaData;i++){
            if(i>=10000 || writer.status!=AVAssetWriterStatusWriting)fail();
            std::this_thread::sleep_for(std::chrono::milliseconds(1));
        }
        if(![adapter appendPixelBuffer:item.pixel withPresentationTime:CMTimeMake(submitted++,rate)])fail();
        CFRelease(item.view);
        CVPixelBufferRelease(item.pixel);
    }
    Tex acquire(id<MTLCommandBuffer> command){
        if(frames.size()==3)flush();
        Item item{nullptr,nullptr,command};
        if(CVPixelBufferPoolCreatePixelBuffer(nullptr,adapter.pixelBufferPool,&item.pixel))fail();
        NSDictionary *attrs=@{(__bridge NSString*)kCVMetalTextureUsage:@(MTLTextureUsageShaderWrite)};
        if(CVMetalTextureCacheCreateTextureFromImage(nullptr,cache,item.pixel,(__bridge CFDictionaryRef)attrs,
           MTLPixelFormatBGRA8Unorm,W,H,0,&item.view))fail();
        frames.push_back(item);
        return CVMetalTextureGetTexture(item.view);
    }
    void finish(){
        while(!frames.empty())flush();
        [writer endSessionAtSourceTime:CMTimeMake(submitted,rate)];
        [input markAsFinished];
        auto done=dispatch_semaphore_create(0);
        [writer finishWritingWithCompletionHandler:^{dispatch_semaphore_signal(done);}];
        if(dispatch_semaphore_wait(done,dispatch_time(DISPATCH_TIME_NOW,30*NSEC_PER_SEC))
            ||writer.status!=AVAssetWriterStatusCompleted)fail();
        CFRelease(cache);
        std::cerr<<"frames "<<submitted<<" GPU seconds "<<gpuSeconds<<std::endl;
    }
};
