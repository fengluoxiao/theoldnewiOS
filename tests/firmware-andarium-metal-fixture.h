#pragma once

#import <Metal/Metal.h>
#include <stdint.h>
#include <string.h>

static inline NSDictionary *ONFAndariumMetalReadback(id<MTLDevice> device) {
    NSError *error = nil;
    NSString *source = @"#include <metal_stdlib>\n"
                        "using namespace metal;\n"
                        "kernel void fill_words(device uint *words [[buffer(0)]],\n"
                        "                       uint index [[thread_position_in_grid]]) {\n"
                        "    words[index] = 0x6e9b4a21u ^ (index * 257u);\n"
                        "}\n";
    id<MTLLibrary> library = [device newLibraryWithSource:source options:nil error:&error];
    id<MTLFunction> function = [library newFunctionWithName:@"fill_words"];
    if (!function) return @{@"error": error.localizedDescription ?: @"Metal function not found"};

    id<MTLComputePipelineState> pipeline = [device newComputePipelineStateWithFunction:function error:&error];
    if (!pipeline) return @{@"error": error.localizedDescription ?: @"Metal pipeline not created"};

    constexpr NSUInteger wordCount = 64;
    constexpr NSUInteger byteCount = wordCount * sizeof(uint32_t);
    __attribute__((objc_precise_lifetime)) id<MTLBuffer> output =
        [device newBufferWithLength:byteCount options:MTLResourceStorageModeShared];
    id<MTLCommandQueue> queue = [device newCommandQueue];
    id<MTLCommandBuffer> commands = [queue commandBuffer];
    id<MTLComputeCommandEncoder> encoder = [commands computeCommandEncoder];
    void *contents = output.contents;
    if (!encoder || !contents || pipeline.maxTotalThreadsPerThreadgroup == 0) {
        return @{@"error": @"Metal command encoder or shared buffer unavailable"};
    }
    memset(contents, 0, byteCount);
    [encoder setComputePipelineState:pipeline];
    [encoder setBuffer:output offset:0 atIndex:0];
    [encoder dispatchThreads:MTLSizeMake(wordCount, 1, 1)
        threadsPerThreadgroup:MTLSizeMake(MIN(wordCount, pipeline.maxTotalThreadsPerThreadgroup), 1, 1)];
    [encoder endEncoding];

    dispatch_semaphore_t completion = dispatch_semaphore_create(0);
    [commands addCompletedHandler:^(id<MTLCommandBuffer> completed) {
        (void)completed;
        dispatch_semaphore_signal(completion);
    }];
    [commands commit];
    if (dispatch_semaphore_wait(completion, dispatch_time(DISPATCH_TIME_NOW, 10 * NSEC_PER_SEC))) {
        return @{@"error": @"Metal readback timed out"};
    }
    if (commands.status != MTLCommandBufferStatusCompleted) {
        return @{@"error": commands.error.localizedDescription ?: @"Metal commands failed"};
    }
    const uint32_t *words = static_cast<const uint32_t *>(contents);
    NSUInteger matches = 0;
    for (NSUInteger index = 0; index < wordCount; ++index) {
        if (words[index] == (0x6e9b4a21u ^ (static_cast<uint32_t>(index) * 257u))) ++matches;
    }
    return @{
        @"device": device.name ?: @"",
        @"words_expected": @(wordCount),
        @"words_matched": @(matches),
        @"command_completed": @YES,
        @"guest_vgpu_verified": @NO,
    };
}
