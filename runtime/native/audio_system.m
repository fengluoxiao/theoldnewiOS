/* This Source Code Form is subject to the Mozilla Public License, v. 2.0. */
#import <AVFoundation/AVFoundation.h>
#include <stdatomic.h>
#include <stdint.h>
#include <stdlib.h>
#include <string.h>

// Celestial and other legacy clients share this public-API audio service.
// Only owned property-list bytes and scalar event flags cross the ABI.
static atomic_uint pending_events;
@interface ONAudioSystemObserver : NSObject
@property(nonatomic, strong) NSArray *tokens;
@end
@implementation ONAudioSystemObserver
- (instancetype)init {
    if ((self = [super init])) {
        AVAudioSession *session = AVAudioSession.sharedInstance;
        [session addObserver:self forKeyPath:@"outputVolume"
                     options:0 context:NULL];
        NSMutableArray *tokens = [NSMutableArray new];
        NSArray *names = @[AVAudioSessionRouteChangeNotification,
                           AVAudioSessionMediaServicesWereLostNotification,
                           AVAudioSessionMediaServicesWereResetNotification];
        for (NSUInteger i = 0; i < names.count; ++i) {
            unsigned event = 1u << (i + 1);
            id token = [NSNotificationCenter.defaultCenter
                addObserverForName:names[i] object:session queue:nil
                usingBlock:^(NSNotification *note) {
                    atomic_fetch_or_explicit(&pending_events, event, memory_order_release);
                }];
            [tokens addObject:token];
        }
        self.tokens = tokens;
    }
    return self;
}
- (void)observeValueForKeyPath:(NSString *)path ofObject:(id)object
                       change:(NSDictionary *)change context:(void *)context {
    if ([path isEqualToString:@"outputVolume"])
        atomic_fetch_or_explicit(&pending_events, 1u, memory_order_release);
}
@end
static void observe_audio_system(void) {
    static ONAudioSystemObserver *observer;
    static dispatch_once_t once;
    dispatch_once(&once, ^{ observer = [ONAudioSystemObserver new]; });
}
uint32_t oldnewios_audio_system_events(void) {
    return atomic_exchange_explicit(&pending_events, 0, memory_order_acq_rel);
}
void *oldnewios_audio_system_copy(uint32_t *length) {
    if (!length) return NULL;
    *length = 0;
    @autoreleasepool {
        observe_audio_system();
        AVAudioSession *session = AVAudioSession.sharedInstance;
        NSMutableArray *outputs = [NSMutableArray new];
        for (AVAudioSessionPortDescription *port in session.currentRoute.outputs)
            [outputs addObject:@{@"type":port.portType, @"name":port.portName,
                                 @"uid":port.UID}];
        NSDictionary *snapshot = @{@"volume":@(session.outputVolume),
            @"category":session.category, @"mode":session.mode,
            @"sampleRate":@(session.sampleRate),
            @"outputChannels":@(session.outputNumberOfChannels), @"outputs":outputs};
        NSData *data = [NSPropertyListSerialization dataWithPropertyList:snapshot
            format:NSPropertyListBinaryFormat_v1_0 options:0 error:NULL];
        if (!data || data.length > UINT32_MAX) return NULL;
        void *bytes = malloc(data.length);
        if (!bytes) return NULL;
        memcpy(bytes, data.bytes, data.length);
        *length = (uint32_t)data.length;
        return bytes;
    }
}
void oldnewios_audio_system_free(void *bytes) { free(bytes); }
