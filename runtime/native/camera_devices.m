/* This Source Code Form is subject to the Mozilla Public License, v. 2.0. */
#import <AVFoundation/AVFoundation.h>
#include <stdint.h>
#include <stdlib.h>
#include <string.h>

// Native device discovery, not a manufactured front/back pair. The public
// compatibility enumeration includes the host's connected devices and IDs.
static NSString *captureIdentity(AVCaptureDevice *device) {
    if (device.uniqueID) return [@"id:" stringByAppendingString:device.uniqueID];
    // Some native devices (including the simulator audio device) have nil IDs.
    // Give their ObjC object identity an internal token; never expose this as
    // a hardware uniqueID, and never serialize a native pointer to the guest.
    static NSMapTable *identities;
    static uint64_t nextIdentity;
    static dispatch_once_t once;
    dispatch_once(&once, ^{
        identities = [NSMapTable mapTableWithKeyOptions:NSPointerFunctionsWeakMemory | NSPointerFunctionsObjectPointerPersonality
                                         valueOptions:NSPointerFunctionsStrongMemory];
    });
    @synchronized(identities) {
        NSNumber *token = [identities objectForKey:device];
        if (!token) { token = @(++nextIdentity); [identities setObject:token forKey:device]; }
        return [@"object:" stringByAppendingString:token.stringValue];
    }
}
void *oldnewios_camera_devices_copy(uint32_t *length) {
    if (!length) return NULL;
    *length = 0;
    @autoreleasepool { @try {
        NSMutableArray *records = [NSMutableArray new];
        NSArray<AVMediaType> *mediaTypes = @[AVMediaTypeVideo, AVMediaTypeAudio, AVMediaTypeMuxed];
        for (AVCaptureDevice *device in AVCaptureDevice.devices) {
            NSMutableArray *types = [NSMutableArray new], *defaults = [NSMutableArray new];
            for (AVMediaType type in mediaTypes) {
                if (![device hasMediaType:type]) continue;
                [types addObject:type];
                AVCaptureDevice *nativeDefault = [AVCaptureDevice defaultDeviceWithMediaType:type];
                if (nativeDefault == device || (device.uniqueID && [nativeDefault.uniqueID isEqualToString:device.uniqueID]))
                    [defaults addObject:type];
            }
            NSMutableDictionary *record = [@{@"identity":captureIdentity(device),
                @"position":@(device.position), @"types":types, @"defaults":defaults,
                @"flash":@(device.hasFlash), @"torch":@(device.hasTorch)} mutableCopy];
            if (device.uniqueID) record[@"id"] = device.uniqueID;
            if (device.localizedName) record[@"name"] = device.localizedName;
            [records addObject:record];
        }
        NSData *data = [NSPropertyListSerialization dataWithPropertyList:records
            format:NSPropertyListBinaryFormat_v1_0 options:0 error:NULL];
        if (!data || data.length > UINT32_MAX) return NULL;
        void *bytes = malloc(data.length);
        if (!bytes) return NULL;
        memcpy(bytes, data.bytes, data.length); *length = (uint32_t)data.length;
        return bytes;
    } @catch (NSException *exception) {
        NSLog(@"[CAMERA-DISCOVERY-ERROR] %@: %@", exception.name, exception.reason);
        return NULL;
    } }
}
void oldnewios_camera_devices_free(void *bytes) { free(bytes); }
static AVMediaType capture_type(uint32_t kind) {
    return kind == 0 ? AVMediaTypeVideo : kind == 1 ? AVMediaTypeAudio : nil;
}
int32_t oldnewios_camera_authorization(uint32_t kind) {
    AVMediaType type = capture_type(kind);
    return type ? (int32_t)[AVCaptureDevice authorizationStatusForMediaType:type] : -1;
}
static NSMutableDictionary<NSNumber *, id> *permissions(void) {
    static NSMutableDictionary *requests;
    static dispatch_once_t once;
    dispatch_once(&once, ^{ requests = [NSMutableDictionary new]; });
    return requests;
}
uint64_t oldnewios_camera_request_authorization(uint32_t kind) {
    AVMediaType type = capture_type(kind);
    if (!type) return 0;
    NSMutableDictionary *requests = permissions();
    static uint64_t nextToken;
    uint64_t token;
    @synchronized(requests) { token = ++nextToken; requests[@(token)] = NSNull.null; }
    [AVCaptureDevice requestAccessForMediaType:type completionHandler:^(BOOL granted) {
        @synchronized(requests) {
            if (requests[@(token)]) requests[@(token)] = @(granted);
        }
    }];
    return token;
}
int32_t oldnewios_camera_poll_authorization(uint64_t token) {
    NSMutableDictionary *requests = permissions();
    @synchronized(requests) {
        id value = requests[@(token)];
        if (!value) return -2;
        if (value == NSNull.null) return -1;
        [requests removeObjectForKey:@(token)];
        return [value boolValue] ? 1 : 0;
    }
}
void oldnewios_camera_forget_authorization(uint64_t token) {
    NSMutableDictionary *requests = permissions();
    @synchronized(requests) { [requests removeObjectForKey:@(token)]; }
}
