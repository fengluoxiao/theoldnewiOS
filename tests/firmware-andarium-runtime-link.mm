// SPDX-License-Identifier: GPL-2.0-or-later
// Link only: the native validation app must supply the view, signed runtime,
// release and entitlements. CI does not execute this iPhoneOS binary.
#import "AndariumRuntime.h"

int main(void) {
    @autoreleasepool {
        return ONFMakeEmbeddedAndariumRuntimeForValidation(nullptr) ? 0 : 1;
    }
}
