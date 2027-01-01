#pragma once

#import <UIKit/UIKit.h>
#include <math.h>

static inline NSInteger ONFHostBatteryPercent(float level) {
    if (!isfinite(level) || level < 0.0f || level > 1.0f) return NSNotFound;
    return (NSInteger)lroundf(level * 100.0f);
}

static inline UIDeviceBatteryState ONFHostBatteryState(UIDeviceBatteryState state) {
    switch (state) {
        case UIDeviceBatteryStateUnplugged:
        case UIDeviceBatteryStateCharging:
        case UIDeviceBatteryStateFull:
            return state;
        default:
            return UIDeviceBatteryStateUnknown;
    }
}
