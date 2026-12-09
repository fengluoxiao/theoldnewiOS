/* This Source Code Form is subject to the terms of the Mozilla Public
 * License, v. 2.0. If a copy of the MPL was not distributed with this
 * file, You can obtain one at https://mozilla.org/MPL/2.0/. */
#import <AVFoundation/AVFoundation.h>
#include <stdint.h>
#include <stdlib.h>
#include <string.h>

// One coherent native snapshot. No native object or guest pointer crosses ABI.
void *oldnewios_audio_route_copy(uint32_t *length) {
    *length = 0;
    @autoreleasepool {
        AVAudioSessionRouteDescription *route = AVAudioSession.sharedInstance.currentRoute;
        if (!route) return NULL;
        NSMutableArray *inputs = [NSMutableArray new], *outputs = [NSMutableArray new];
        for (AVAudioSessionPortDescription *port in route.inputs)
            [inputs addObject:@{@"RouteDetailedDescription_PortType": port.portType}];
        for (AVAudioSessionPortDescription *port in route.outputs)
            [outputs addObject:@{@"RouteDetailedDescription_PortType": port.portType}];
        NSDictionary *description = @{@"RouteDetailedDescription_Inputs": inputs,
                                      @"RouteDetailedDescription_Outputs": outputs};
        NSData *data = [NSPropertyListSerialization dataWithPropertyList:description
            format:NSPropertyListBinaryFormat_v1_0 options:0 error:NULL];
        if (!data || data.length > UINT32_MAX) return NULL;
        void *bytes = malloc(data.length);
        if (!bytes) return NULL;
        memcpy(bytes, data.bytes, data.length);
        *length = (uint32_t)data.length;
        return bytes;
    }
}
void oldnewios_audio_route_free(void *bytes) { free(bytes); }
