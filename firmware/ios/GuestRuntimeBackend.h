// GPL-2.0-or-later. Host controls for an in-process guest runtime.
#ifndef ONFW_GUEST_RUNTIME_BACKEND_H
#define ONFW_GUEST_RUNTIME_BACKEND_H

#import <CoreGraphics/CoreGraphics.h>
#import <Foundation/Foundation.h>
#include <stddef.h>
#include <stdint.h>

@class UIView;

typedef NS_ENUM(NSInteger, ONFGuestRuntimeState) {
    ONFGuestRuntimeStateCreated = 0,
    ONFGuestRuntimeStateLoaded = 1,
    ONFGuestRuntimeStateReady = 2,
    ONFGuestRuntimeStateRunning = 3,
    ONFGuestRuntimeStateExited = 4,
    ONFGuestRuntimeStateFailed = 5,
};

typedef NS_ENUM(NSInteger, ONFGuestTouchAction) {
    ONFGuestTouchActionBegin = 0,
    ONFGuestTouchActionMove = 1,
    ONFGuestTouchActionEnd = 2,
    ONFGuestTouchActionCancel = 3,
};

typedef NS_ENUM(NSInteger, ONFGuestTabletAction) {
    ONFGuestTabletActionUp = 0,
    ONFGuestTabletActionDown = 1,
    ONFGuestTabletActionMove = 2,
};

// Host controls after launch admission. Launch arguments, image verification,
// and engine startup remain inside each backend. Callbacks run on the main
// queue; Running reports CPU execution, not a loaded desktop.
@protocol ONFGuestRuntimeBackend <NSObject>
@property(nonatomic, readonly) NSInteger maximumContacts;
@property(nonatomic, copy) void (^stateChanged)(ONFGuestRuntimeState state);
@property(nonatomic, copy) void (^stopped)(NSError *error);
- (BOOL)isExecutionPrepared;
- (BOOL)cancelPendingStart;
- (BOOL)isReady;
- (BOOL)isRunning;
// Frames are top-down packed BGRX with stride == width * 4. A successful
// copy returns bytes copied; a missing frame or insufficient capacity fails.
- (BOOL)displayInfoWidth:(uint32_t *)width height:(uint32_t *)height
                  stride:(uint32_t *)stride serial:(uint32_t *)serial;
- (int)copyFrameInto:(void *)destination capacity:(size_t)capacity
                width:(uint32_t *)width height:(uint32_t *)height
               stride:(uint32_t *)stride serial:(uint32_t *)serial;
// The host supplies stable slots and top-left-origin coordinates in [0, 1].
// End/Cancel release the slot; input after stop must fail safely.
- (BOOL)touchSlot:(unsigned)slot action:(ONFGuestTouchAction)action
      normalizedX:(double)x normalizedY:(double)y;
- (BOOL)tabletAction:(ONFGuestTabletAction)action
         normalizedX:(double)x normalizedY:(double)y;
- (BOOL)home;
- (BOOL)pause;
- (BOOL)resume;
- (BOOL)shutdown;

@optional
- (BOOL)hasReceivedDisplayFrame;
- (uint64_t)jitCodeCacheBytes;
- (NSString *)hostVulkanStatus;
- (BOOL)canRetryLaunchInProcess;
// Implement both getters to present directly. The view must be unparented
// before mounting and stable for the run, including before isRunning. A nil
// view or absent getters keep frame-copy presentation. The size is the guest
// raster size used for aspect fit. Only the host view accepts UIKit touch.
- (UIView * _Nullable)nativeDisplayView;
- (CGSize)nativeGuestDisplaySize;
// First mounted layout and later measured bounds/scale changes, on the main
// thread along with both getters. The view is in a window with positive bounds.
// This only reports display geometry, not a frame or a boot milestone.
- (void)nativeDisplayViewDidLayout:(UIView *)view;
@end

#endif
