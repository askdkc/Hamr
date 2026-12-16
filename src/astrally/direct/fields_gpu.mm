#import <Metal/Metal.h>
#import <Foundation/Foundation.h>
#include <cstring>

// Both temporal directions share a single encoding, static topology and
// persistent unified memory. Never publish a partially completed field.
struct Session {
    id<MTLDevice> dev;
    id<MTLCommandQueue> queue;
    id<MTLComputePipelineState> pipe;
    id<MTLBuffer> shared[3],pair[2][4];
    unsigned w,h;
};
extern "C" void destroy(Session *s) { delete s; }
extern "C" Session* create(const char *source,unsigned w,unsigned h,unsigned nv,
                           unsigned nf,const void* triangles) {
    @autoreleasepool {
        auto s=new Session{};
        s->dev=MTLCreateSystemDefaultDevice();
        s->queue=[s->dev newCommandQueue];
        NSError *err=nil;
        auto lib=[s->dev newLibraryWithSource:[NSString stringWithUTF8String:source]
                                 options:nil error:&err];
        if(lib)s->pipe=[s->dev newComputePipelineStateWithFunction:[lib newFunctionWithName:@"transport"] error:&err];
        if(!s->pipe||!s->queue){delete s;return nullptr;}
        s->w=w;s->h=h;
        size_t n=size_t(w)*h;
        size_t sizes[]={16*n,4*n,12ul*nf,12ul*nv,16*n,4*n,12*n};
        for(int j=0;j<2;j++)for(int k=(j?3:0);k<7;k++){
            auto buf=[s->dev newBufferWithLength:sizes[k] options:MTLResourceStorageModeShared];
            if(!buf){delete s;return nullptr;}
            if(k<3)s->shared[k]=buf; else s->pair[j][k-3]=buf;
        }
        memcpy(s->shared[2].contents,triangles,sizes[2]);
        return s;
    }
}
extern "C" int dispatch_fields(Session *s,const void* here,const void* ids,
                              void **inputs,void **outputs) {
    @autoreleasepool {
        for(int j=0;j<2;j++){
            auto b=s->shared[j];
            memcpy(b.contents,j?ids:here,b.length);
        }
        auto cb=[s->queue commandBuffer];
        auto enc=[cb computeCommandEncoder];
        if(!enc)return 1;
        [enc setComputePipelineState:s->pipe];
        for(int k=0;k<3;k++)[enc setBuffer:s->shared[k] offset:0 atIndex:k];
        unsigned dims[]={s->w,s->h};
        [enc setBytes:dims length:sizeof(dims) atIndex:7];
        for(int j=0;j<2;j++)if(outputs[j]){
            for(int k=0;k<4;k++){
                auto buf=s->pair[j][k];
                if(k<3)memcpy(buf.contents,inputs[j*3+k],buf.length);
                [enc setBuffer:buf offset:0 atIndex:k+3];
            }
            [enc dispatchThreads:MTLSizeMake(s->w,s->h,1) threadsPerThreadgroup:MTLSizeMake(16,16,1)];
        }
        [enc endEncoding];
        [cb commit];
        [cb waitUntilCompleted];
        if(cb.status!=MTLCommandBufferStatusCompleted)return 2;
        for(int j=0;j<2;j++)if(outputs[j]){
            auto buf=s->pair[j][3];memcpy(outputs[j],buf.contents,buf.length);
        }
        return 0;
    }
}
