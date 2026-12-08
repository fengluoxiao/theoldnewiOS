/* This Source Code Form is subject to the terms of the Mozilla Public
 * License, v. 2.0. If a copy of the MPL was not distributed with this
 * file, You can obtain one at https://mozilla.org/MPL/2.0/. */
#import <CoreMotion/CoreMotion.h>
#import <Foundation/Foundation.h>
#include <stdint.h>
#include <math.h>
#include <string.h>

// Only scalar snapshots cross into the ARM32 runtime. No guest pointer or
// guest callback is ever used on a native Core Motion worker thread.
@interface ONMotion : NSObject
@property(nonatomic, strong) CMMotionManager *manager;
@property(nonatomic, strong) NSMutableDictionary<NSNumber *, NSArray<NSNumber *> *> *requests;
@end
@implementation ONMotion
- (instancetype)init {
    if ((self = [super init])) {
        _manager = [CMMotionManager new];
        _requests = [NSMutableDictionary new];
    }
    return self;
}
@end
static ONMotion *service(void) {
    static ONMotion *instance;
    static dispatch_once_t once;
    dispatch_once(&once, ^{ instance = [ONMotion new]; });
    return instance;
}
void oldnewios_motion_request(uint64_t owner, uint32_t mask, double interval) {
    ONMotion *s = service();
    @synchronized(s) {
        if (!isfinite(interval) || interval <= 0) interval = 1.0 / 100.0;
        interval = fmax(1.0 / 200.0, fmin(interval, 60.0));
        if (mask) s.requests[@(owner)] = @[@(mask), @(interval)];
        else [s.requests removeObjectForKey:@(owner)];
        uint32_t aggregate = 0;
        double fastest = 60.0;
        for (NSArray<NSNumber *> *request in s.requests.allValues) {
            aggregate |= request[0].unsignedIntValue;
            fastest = fmin(fastest, request[1].doubleValue);
        }
        CMMotionManager *m = s.manager;
        m.accelerometerUpdateInterval = fastest;
        m.gyroUpdateInterval = fastest;
        m.deviceMotionUpdateInterval = fastest;
        if ((aggregate & 1) && m.accelerometerAvailable) {
            if (!m.accelerometerActive) [m startAccelerometerUpdates];
        } else if (m.accelerometerActive) [m stopAccelerometerUpdates];
        if ((aggregate & 2) && m.gyroAvailable) {
            if (!m.gyroActive) [m startGyroUpdates];
        } else if (m.gyroActive) [m stopGyroUpdates];
        if ((aggregate & 4) && m.deviceMotionAvailable) {
            if (!m.deviceMotionActive) [m startDeviceMotionUpdates];
        } else if (m.deviceMotionActive) [m stopDeviceMotionUpdates];
    }
}
uint32_t oldnewios_motion_snapshot(double *out, uint32_t count) {
    ONMotion *s = service();
    @synchronized(s) {
        CMMotionManager *m = s.manager;
        uint32_t flags = (m.accelerometerAvailable ? 1 : 0) |
                         (m.gyroAvailable ? 2 : 0) | (m.deviceMotionAvailable ? 4 : 0);
        if (!out || count < 34) return flags;
        memset(out, 0, 34 * sizeof(double));
        CMAccelerometerData *a = m.accelerometerData;
        if (m.accelerometerActive && a) {
            flags |= 1 << 8;
            out[0] = a.timestamp;
            out[1] = a.acceleration.x; out[2] = a.acceleration.y; out[3] = a.acceleration.z;
        }
        CMGyroData *g = m.gyroData;
        if (m.gyroActive && g) {
            flags |= 1 << 9;
            out[4] = g.timestamp;
            out[5] = g.rotationRate.x; out[6] = g.rotationRate.y; out[7] = g.rotationRate.z;
        }
        CMDeviceMotion *d = m.deviceMotion;
        if (m.deviceMotionActive && d) {
            flags |= 1 << 10;
            out[8] = d.timestamp;
            out[9] = d.gravity.x; out[10] = d.gravity.y; out[11] = d.gravity.z;
            out[12] = d.userAcceleration.x; out[13] = d.userAcceleration.y; out[14] = d.userAcceleration.z;
            out[15] = d.rotationRate.x; out[16] = d.rotationRate.y; out[17] = d.rotationRate.z;
            out[18] = d.attitude.roll; out[19] = d.attitude.pitch; out[20] = d.attitude.yaw;
            CMQuaternion q = d.attitude.quaternion;
            out[21] = q.x; out[22] = q.y; out[23] = q.z; out[24] = q.w;
            CMRotationMatrix r = d.attitude.rotationMatrix;
            double matrix[9] = {r.m11,r.m12,r.m13,r.m21,r.m22,r.m23,r.m31,r.m32,r.m33};
            memcpy(out + 25, matrix, sizeof(matrix));
        }
        return flags;
    }
}
void oldnewios_motion_reset(void) {
    ONMotion *s = service();
    @synchronized(s) {
        [s.requests removeAllObjects];
        [s.manager stopAccelerometerUpdates]; [s.manager stopGyroUpdates]; [s.manager stopDeviceMotionUpdates];
    }
}
