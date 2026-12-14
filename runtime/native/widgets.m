/* This Source Code Form is subject to the Mozilla Public License, v. 2.0. */
#import <UIKit/UIKit.h>
#include <math.h>

// The guest's run loop can continue while the host is backgrounded for audio.
// Do not submit Metal-backed GL work until UIKit allows it again.
uint8_t oldnewios_host_backgrounded(void) {
    return NSThread.isMainThread &&
        UIApplication.sharedApplication.applicationState == UIApplicationStateBackground;
}

// Query the current native UIKit geometry rather than assuming the historical
// 216-point picker height on every device and orientation. All output pointers
// refer to native Rust stack storage, never guest memory.
float oldnewios_picker_natural_height(void) {
    if (!NSThread.isMainThread) return 0;
    @autoreleasepool {
        UIPickerView *picker = [[UIPickerView alloc] initWithFrame:CGRectZero];
        CGFloat height = picker.frame.size.height;
        return isfinite(height) && height > 0 ? (float)height : 0;
    }
}
