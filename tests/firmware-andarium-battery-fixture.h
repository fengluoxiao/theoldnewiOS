#pragma once

#import "HostBatteryStatus.h"

static inline NSString *ONFAndariumBatteryStateName(UIDeviceBatteryState state) {
    switch (ONFHostBatteryState(state)) {
        case UIDeviceBatteryStateUnplugged: return @"unplugged";
        case UIDeviceBatteryStateCharging: return @"charging";
        case UIDeviceBatteryStateFull: return @"full";
        case UIDeviceBatteryStateUnknown:
        default: return @"unknown";
    }
}

static inline NSDictionary *ONFAndariumBatteryNormalizationContract(void) {
    const float levels[] = {NAN, -1.0f, 0.0f, 0.405f, 1.0f, 1.01f};
    const NSInteger percentages[] = {NSNotFound, NSNotFound, 0, 41, 100, NSNotFound};
    BOOL levelsPassed = YES;
    for (NSUInteger index = 0; index < sizeof(levels) / sizeof(levels[0]); ++index) {
        if (ONFHostBatteryPercent(levels[index]) != percentages[index]) {
            levelsPassed = NO;
            break;
        }
    }
    BOOL statesPassed =
        [ONFAndariumBatteryStateName(UIDeviceBatteryStateUnknown) isEqualToString:@"unknown"] &&
        [ONFAndariumBatteryStateName(UIDeviceBatteryStateUnplugged) isEqualToString:@"unplugged"] &&
        [ONFAndariumBatteryStateName(UIDeviceBatteryStateCharging) isEqualToString:@"charging"] &&
        [ONFAndariumBatteryStateName(UIDeviceBatteryStateFull) isEqualToString:@"full"] &&
        [ONFAndariumBatteryStateName((UIDeviceBatteryState)NSIntegerMax) isEqualToString:@"unknown"];
    return @{
        @"passed": @(levelsPassed && statesPassed),
        @"level_cases": @6,
        @"state_cases": @5,
    };
}

static inline NSDictionary *ONFAndariumBatterySimulatorSnapshot(UIDevice *device) {
    NSDictionary *contract = ONFAndariumBatteryNormalizationContract();
    BOOL wasEnabled = device.batteryMonitoringEnabled;
    device.batteryMonitoringEnabled = YES;
    float level = device.batteryLevel;
    UIDeviceBatteryState state = device.batteryState;
    device.batteryMonitoringEnabled = wasEnabled;

    NSInteger percent = ONFHostBatteryPercent(level);
    return @{
        @"physical_device": @NO,
        @"source": @"UIKit UIDevice; iOS Simulator host only",
        @"monitoring_enabled_restored": @(device.batteryMonitoringEnabled == wasEnabled),
        @"level_percent": percent == NSNotFound ? (id)NSNull.null : @(percent),
        @"charge_state": ONFAndariumBatteryStateName(state),
        @"normalization_contract": contract,
        @"host_to_guest_sync_verified": @NO,
    };
}
