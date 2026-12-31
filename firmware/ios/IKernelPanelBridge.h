// SPDX-License-Identifier: GPL-3.0-or-later
#ifndef ONFW_IKERNEL_PANEL_BRIDGE_H
#define ONFW_IKERNEL_PANEL_BRIDGE_H

#import <Foundation/Foundation.h>
#include <stdint.h>

@class UIView;

NS_ASSUME_NONNULL_BEGIN

typedef NS_ENUM(uint32_t, IKernelPanelTouchPhase) {
    IKernelPanelTouchPhaseDown = 0,
    IKernelPanelTouchPhaseMove = 1,
    IKernelPanelTouchPhaseUp = 2,
    IKernelPanelTouchPhaseCancel = 3,
};

// Transport-only client for iDroid-ios18's pinned kernel/hostlink.h protocol.
// It presents IDFB/IDPW data and sends IDTM/IDTC touch samples. It does not
// launch ikernel, Darwin, launchd, SpringBoard, or an iOS guest.
@interface IKernelPanelBridge : NSObject

@property(nonatomic, readonly) UIView *displayView;
@property(nonatomic, readonly, getter=isConnected) BOOL connected;
// Callbacks run on the main queue.
@property(nonatomic, copy, nullable) void (^connectionChanged)(BOOL connected,
                                                               NSError * _Nullable error);
@property(nonatomic, copy, nullable) void (^frameReceived)(uint32_t width,
                                                           uint32_t height,
                                                           uint32_t sequence);
@property(nonatomic, copy, nullable) void (^powerStateChanged)(BOOL screenOn,
                                                               uint32_t refreshRate,
                                                               uint32_t brightnessSliderPlusOne);

// The caller transfers ownership of a connected SOCK_STREAM descriptor on
// success; on failure the caller still owns it. Call on the main queue because
// this object creates a UIKit display view. This fd can be returned by
// kernarium_runtime_loader_connect_vsock after the Linux guest has started.
- (nullable instancetype)initWithConnectedSocket:(int)connectedSocket
                                            error:(NSError * _Nullable * _Nullable)error;

- (void)start;
- (void)stop;

// Coordinates are top-left-origin normalized values in [0, 1]. Slots remain
// stable for a contact; the bridge supports the pinned ten-contact maximum.
// Returns whether the sample was queued, not whether the guest received it.
- (BOOL)sendTouchSlot:(uint32_t)slot
                 phase:(IKernelPanelTouchPhase)phase
                     x:(double)x
                     y:(double)y;

@end

NS_ASSUME_NONNULL_END
#endif
