// SPDX-License-Identifier: GPL-2.0-or-later
// Link only: the host project must supply an app-scoped official memory
// entitlement and the reviewed Android payload before invoking this factory.
#import "AndariumRuntime.h"

int main(void) {
    @autoreleasepool {
        return ONFMakeEmbeddedAndariumRuntimeForValidation(nullptr) ? 0 : 1;
    }
}
