/* This Source Code Form is subject to the terms of the Mozilla Public
 * License, v. 2.0. If a copy of the MPL was not distributed with this
 * file, You can obtain one at https://mozilla.org/MPL/2.0/. */
#import <AVFoundation/AVFoundation.h>
#import <AudioToolbox/AudioToolbox.h>
#include <stdint.h>
#include <string.h>
#include <math.h>

@interface ONCapture : NSObject {
@public
    AudioQueueRef queue;
    AudioQueueBufferRef buffers[3];
    NSLock *lock;
    NSMutableData *ring;
    uint64_t readOffset, writeOffset;
    uint32_t frameBytes;
    BOOL running, disposed, sessionClaimed;
    OSStatus error;
}
- (OSStatus)start;
- (void)close;
@end
static NSUInteger sessionUsers;
static NSString *previousCategory, *previousMode;
static AVAudioSessionCategoryOptions previousOptions;
static OSStatus claimSession(ONCapture *s) {
    @synchronized(ONCapture.class) {
        if (s->sessionClaimed) return 0;
        AVAudioSession *session = AVAudioSession.sharedInstance;
        NSError *error = nil;
        if (!sessionUsers) {
            previousCategory = session.category; previousMode = session.mode;
            previousOptions = session.categoryOptions;
            if (![session setCategory:AVAudioSessionCategoryPlayAndRecord
                                 mode:AVAudioSessionModeDefault
                              options:AVAudioSessionCategoryOptionMixWithOthers |
                                      AVAudioSessionCategoryOptionDefaultToSpeaker error:&error]) {
                return (OSStatus)error.code;
            }
            if (![session setActive:YES error:&error]) return (OSStatus)error.code;
        }
        sessionUsers++; s->sessionClaimed = YES;
        return 0;
    }
}
static void capture(void *context, AudioQueueRef queue, AudioQueueBufferRef buffer,
                    const AudioTimeStamp *time, UInt32 packets,
                    const AudioStreamPacketDescription *descriptions) {
    ONCapture *s = (__bridge ONCapture *)context;
    [s->lock lock];
    BOOL running = s->running && !s->disposed;
    if (running) {
        uint32_t bytes = buffer->mAudioDataByteSize;
        uint32_t capacity = (uint32_t)s->ring.length;
        if (bytes > capacity) bytes = capacity;
        bytes -= bytes % s->frameBytes;
        const uint8_t *source = buffer->mAudioData;
        source += buffer->mAudioDataByteSize - bytes;
        for (uint32_t i = 0; i < bytes; i++) {
            ((uint8_t *)s->ring.mutableBytes)[(s->writeOffset + i) % capacity] = source[i];
        }
        s->writeOffset += bytes;
        if (s->writeOffset - s->readOffset > capacity) s->readOffset = s->writeOffset - capacity;
    }
    [s->lock unlock];
    if (running) AudioQueueEnqueueBuffer(queue, buffer, 0, NULL);
}
@implementation ONCapture
- (instancetype)init {
    if ((self = [super init])) { lock = [NSLock new]; }
    return self;
}
- (OSStatus)start {
    [lock lock];
    if (disposed) { [lock unlock]; return -50; }
    running = YES;
    readOffset = writeOffset = 0;
    [lock unlock];
    AVAudioApplicationRecordPermission permission = AVAudioApplication.sharedInstance.recordPermission;
    if (permission == AVAudioApplicationRecordPermissionDenied) {
        [lock lock]; running = NO; error = (OSStatus)0x7065726d; [lock unlock];
        return error; // 'perm': report denial rather than fabricate microphone samples.
    }
    if (permission == AVAudioApplicationRecordPermissionUndetermined) {
        __weak ONCapture *weak = self;
        [AVAudioApplication requestRecordPermissionWithCompletionHandler:^(BOOL granted) {
            ONCapture *strong = weak;
            if (!strong) return;
            [strong->lock lock]; BOOL wanted = strong->running && !strong->disposed; [strong->lock unlock];
            if (granted && wanted) [strong start];
            else if (!granted && wanted) { [strong->lock lock]; strong->running = NO; strong->error = (OSStatus)0x7065726d; [strong->lock unlock]; }
        }];
        return 0; // Pending permission; no samples are delivered until native capture runs.
    }
    OSStatus status = claimSession(self);
    if (!status) status = AudioQueueStart(queue, NULL);
    [lock lock]; error = status; if (status) running = NO; [lock unlock];
    return status;
}
- (void)close {
    [lock lock]; disposed = YES; running = NO; [lock unlock];
    if (queue) { AudioQueueDispose(queue, true); queue = NULL; }
    @synchronized(ONCapture.class) {
        if (sessionClaimed) {
            sessionClaimed = NO;
            if (--sessionUsers == 0 && previousCategory) {
                [AVAudioSession.sharedInstance setCategory:previousCategory mode:previousMode
                                                  options:previousOptions error:NULL];
                previousCategory = nil; previousMode = nil;
            }
        }
    }
}
@end
OSStatus oldnewios_capture_create(double rate, uint32_t flags, uint32_t frameBytes,
                                 uint32_t channels, uint32_t bits, void **result) {
    if (!result) return -50;
    *result = NULL;
    if (!isfinite(rate) || rate < 1000 || rate > 192000 || !frameBytes || frameBytes > 32 ||
        !channels || channels > 2 || (flags & kAudioFormatFlagIsNonInterleaved)) return kAudioFormatUnsupportedDataFormatError;
    ONCapture *s = [ONCapture new];
    s->frameBytes = frameBytes;
    uint32_t capacity = ((uint32_t)(rate * 0.5) + 1) * frameBytes;
    s->ring = [NSMutableData dataWithLength:capacity];
    AudioStreamBasicDescription format = { .mSampleRate=rate, .mFormatID=kAudioFormatLinearPCM,
        .mFormatFlags=flags, .mBytesPerPacket=frameBytes, .mFramesPerPacket=1,
        .mBytesPerFrame=frameBytes, .mChannelsPerFrame=channels, .mBitsPerChannel=bits };
    OSStatus status = AudioQueueNewInput(&format, capture, (__bridge void *)s, NULL, NULL, 0, &s->queue);
    for (int i = 0; !status && i < 3; i++) {
        uint32_t bytes = MAX(frameBytes, ((uint32_t)(rate / 100)) * frameBytes);
        status = AudioQueueAllocateBuffer(s->queue, bytes, &s->buffers[i]);
        if (!status) status = AudioQueueEnqueueBuffer(s->queue, s->buffers[i], 0, NULL);
    }
    if (status) { [s close]; return status; }
    *result = (__bridge_retained void *)s;
    return 0;
}
OSStatus oldnewios_capture_start(void *handle) { return [(__bridge ONCapture *)handle start]; }
uint32_t oldnewios_capture_available(void *handle) {
    ONCapture *s = (__bridge ONCapture *)handle;
    [s->lock lock]; uint32_t bytes = (uint32_t)(s->writeOffset - s->readOffset); [s->lock unlock];
    return bytes;
}
uint32_t oldnewios_capture_read(void *handle, uint8_t *out, uint32_t capacity) {
    ONCapture *s = (__bridge ONCapture *)handle;
    [s->lock lock];
    uint32_t bytes = (uint32_t)MIN((uint64_t)capacity, s->writeOffset - s->readOffset);
    bytes -= bytes % s->frameBytes;
    for (uint32_t i = 0; i < bytes; i++) out[i] = ((uint8_t *)s->ring.bytes)[(s->readOffset+i) % s->ring.length];
    s->readOffset += bytes;
    [s->lock unlock];
    return bytes;
}
void oldnewios_capture_pause(void *handle) {
    ONCapture *s = (__bridge ONCapture *)handle;
    [s->lock lock]; s->running = NO; [s->lock unlock];
    AudioQueuePause(s->queue);
}
OSStatus oldnewios_capture_error(void *handle) {
    ONCapture *s = (__bridge ONCapture *)handle;
    [s->lock lock]; OSStatus status = s->error; [s->lock unlock]; return status;
}
void oldnewios_capture_close(void *handle) {
    ONCapture *s = (__bridge_transfer ONCapture *)handle;
    [s close];
}
