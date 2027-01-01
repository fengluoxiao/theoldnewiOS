// SPDX-License-Identifier: GPL-3.0-or-later
#import "IKernelPanelBridge.h"

#import <QuartzCore/QuartzCore.h>
#import <UIKit/UIKit.h>
#import <errno.h>
#include <fcntl.h>
#import <math.h>
#import <poll.h>
#import <string.h>
#import <sys/socket.h>
#import <time.h>
#import <unistd.h>

// Wire layout is pinned to iDroid-ios18/kernel/hostlink.h at
// b534aa4ff51ad004a20562465ad694f84eb6ae03. All records are little-endian;
// reads are streamed and may be partial. Never cast the byte stream to structs.
enum {
    IKernelPanelMaximumDimension = 4096,
    IKernelPanelMaximumFrameBytes = 64 * 1024 * 1024,
    IKernelPanelMaximumContacts = 10,
};

static uint32_t IKernelPanelMagic(char a, char b, char c, char d) {
    return (uint32_t)(uint8_t)a | (uint32_t)(uint8_t)b << 8 |
           (uint32_t)(uint8_t)c << 16 | (uint32_t)(uint8_t)d << 24;
}

static uint32_t IKernelPanelReadLE32(const uint8_t *bytes) {
    return (uint32_t)bytes[0] | (uint32_t)bytes[1] << 8 |
           (uint32_t)bytes[2] << 16 | (uint32_t)bytes[3] << 24;
}

static void IKernelPanelWriteLE32(uint8_t *bytes, uint32_t value) {
    for (unsigned index = 0; index < 4; ++index)
        bytes[index] = (uint8_t)(value >> (index * 8));
}

static void IKernelPanelWriteLE64(uint8_t *bytes, uint64_t value) {
    for (unsigned index = 0; index < 8; ++index)
        bytes[index] = (uint8_t)(value >> (index * 8));
}

static NSError *IKernelPanelError(NSInteger code, NSString *message) {
    return [NSError errorWithDomain:@"OldNewFirmware.IKernelPanelBridge"
                               code:code
                           userInfo:@{NSLocalizedDescriptionKey: message}];
}

static BOOL IKernelPanelWait(int fd, short events, int timeoutMilliseconds) {
    struct pollfd descriptor = {.fd = fd, .events = events, .revents = 0};
    for (;;) {
        int result = poll(&descriptor, 1, timeoutMilliseconds);
        if (result > 0) return (descriptor.revents & (events | POLLERR | POLLHUP | POLLNVAL)) != 0;
        if (result < 0 && errno == EINTR) continue;
        return NO;
    }
}

static BOOL IKernelPanelReadExact(int fd, void *destination, size_t length) {
    uint8_t *bytes = (uint8_t *)destination;
    while (length != 0) {
        ssize_t count = recv(fd, bytes, length, 0);
        if (count < 0 && errno == EINTR) continue;
        if (count < 0 && (errno == EAGAIN || errno == EWOULDBLOCK)) {
            if (IKernelPanelWait(fd, POLLIN, -1)) continue;
            return NO;
        }
        if (count <= 0) { errno = ECONNRESET; return NO; }
        bytes += (size_t)count;
        length -= (size_t)count;
    }
    return YES;
}

static BOOL IKernelPanelDiscardExact(int fd, uint64_t length) {
    uint8_t scratch[16 * 1024];
    while (length != 0) {
        size_t part = (size_t)MIN(length, sizeof(scratch));
        if (!IKernelPanelReadExact(fd, scratch, part)) return NO;
        length -= part;
    }
    return YES;
}

struct IKernelPanelTouchPacket {
    uint8_t bytes[40];
    uint32_t slot;
    IKernelPanelTouchPhase phase;
};

struct IKernelPanelTouchQueue {
    static constexpr size_t capacity = 64;
    IKernelPanelTouchPacket packets[capacity];
    size_t count = 0;

    void remove(size_t index) {
        --count;
        if (index < count)
            memmove(packets + index, packets + index + 1, (count - index) * sizeof(*packets));
    }

    bool push(const IKernelPanelTouchPacket &packet) {
        if (count && packet.phase == IKernelPanelTouchPhaseMove &&
            packets[count - 1].phase == IKernelPanelTouchPhaseMove &&
            packets[count - 1].slot == packet.slot) {
            packets[count - 1] = packet;
            return true;
        }
        if (count == capacity) {
            size_t move = 0;
            while (move < count && packets[move].phase != IKernelPanelTouchPhaseMove) ++move;
            if (move == count) return false;
            remove(move);
        }
        packets[count++] = packet;
        return true;
    }

    bool pop(IKernelPanelTouchPacket &packet) {
        if (!count) return false;
        packet = packets[0];
        remove(0);
        return true;
    }
};

static BOOL IKernelPanelWriteTouch(int fd, const IKernelPanelTouchPacket &packet) {
    const uint8_t *bytes = packet.bytes;
    size_t remaining = sizeof(packet.bytes);
    while (remaining) {
        const ssize_t sent = send(fd, bytes, remaining, 0);
        if (sent < 0 && errno == EINTR) continue;
        if (sent < 0 && (errno == EAGAIN || errno == EWOULDBLOCK)) {
            if (IKernelPanelWait(fd, POLLOUT, 1000)) continue;
            return NO;
        }
        if (sent <= 0) return NO;
        bytes += sent;
        remaining -= (size_t)sent;
    }
    return YES;
}

@class IKernelPanelBridge;

@interface IKernelPanelDisplayView : UIView
@property(nonatomic, weak) IKernelPanelBridge *bridge;
- (BOOL)presentRGBA:(NSData *)pixels width:(uint32_t)width height:(uint32_t)height;
@end

@interface IKernelPanelBridge ()
- (void)readServerPackets;
- (void)drainTouches;
- (void)queueFrame:(NSData *)pixels width:(uint32_t)width height:(uint32_t)height
          sequence:(uint32_t)sequence;
- (nullable NSMutableData *)frameBufferWithLength:(NSUInteger)length;
- (void)recycleFrameBuffer:(NSData *)pixels;
- (void)closeOwnedSocket:(int)fd error:(NSError *)error;
@end

@implementation IKernelPanelDisplayView {
    NSMutableDictionary<NSValue *, NSNumber *> *_touchSlots;
    uint16_t _occupiedSlots;
    CGColorSpaceRef _colorSpace;
    NSData *_presentedFrame;
}

- (instancetype)initWithFrame:(CGRect)frame {
    self = [super initWithFrame:frame];
    if (self) {
        self.multipleTouchEnabled = YES;
        self.userInteractionEnabled = YES;
        self.backgroundColor = UIColor.blackColor;
        self.contentMode = UIViewContentModeScaleAspectFit;
        self.layer.contentsGravity = kCAGravityResizeAspect;
        self.layer.contentsScale = UIScreen.mainScreen.scale;
        self.layer.actions = @{@"contents": NSNull.null};
        _colorSpace = CGColorSpaceCreateDeviceRGB();
        _touchSlots = [NSMutableDictionary dictionary];
    }
    return self;
}

- (void)dealloc {
    self.layer.contents = nil;
    if (_presentedFrame) [self.bridge recycleFrameBuffer:_presentedFrame];
    if (_colorSpace) CGColorSpaceRelease(_colorSpace);
}

- (BOOL)presentRGBA:(NSData *)pixels width:(uint32_t)width height:(uint32_t)height {
    NSAssert(NSThread.isMainThread, @"Panel image must be installed on the main thread");
    if (!_colorSpace || width == 0 || height == 0 ||
        pixels.length != (size_t)width * height * 4) return NO;
    CGDataProviderRef provider = CGDataProviderCreateWithCFData((__bridge CFDataRef)pixels);
    if (!provider) return NO;
    CGImageRef image = CGImageCreate(width, height, 8, 32, (size_t)width * 4,
                                     _colorSpace,
                                     kCGBitmapByteOrder32Big | kCGImageAlphaLast,
                                     provider, NULL, false, kCGRenderingIntentDefault);
    CGDataProviderRelease(provider);
    if (!image) return NO;
    __weak typeof(self) weakSelf = self;
    NSData *previousFrame = _presentedFrame;
    _presentedFrame = pixels;
    [CATransaction begin];
    [CATransaction setDisableActions:YES];
    if (previousFrame) {
        [CATransaction setCompletionBlock:^{
            [weakSelf.bridge recycleFrameBuffer:previousFrame];
        }];
    }
    self.layer.contents = (__bridge id)image;
    [CATransaction commit];
    CGImageRelease(image);
    return YES;
}

- (NSValue *)keyForTouch:(UITouch *)touch {
    return [NSValue valueWithNonretainedObject:touch];
}

- (void)sendTouch:(UITouch *)touch phase:(IKernelPanelTouchPhase)phase {
    if (!self.bridge) return;
    NSValue *key = [self keyForTouch:touch];
    NSNumber *stored = _touchSlots[key];
    uint32_t slot;
    if (phase == IKernelPanelTouchPhaseDown) {
        if (stored) return;
        slot = IKernelPanelMaximumContacts;
        for (uint32_t candidate = 0; candidate < IKernelPanelMaximumContacts; ++candidate) {
            if (!(_occupiedSlots & (uint16_t)(1u << candidate))) { slot = candidate; break; }
        }
        if (slot == IKernelPanelMaximumContacts) return;
        _touchSlots[key] = @(slot);
        _occupiedSlots |= (uint16_t)(1u << slot);
    } else {
        if (!stored) return;
        slot = stored.unsignedIntValue;
    }
    CGPoint point = [touch locationInView:self];
    double x = self.bounds.size.width > 0 ? point.x / self.bounds.size.width : 0;
    double y = self.bounds.size.height > 0 ? point.y / self.bounds.size.height : 0;
    x = fmin(1.0, fmax(0.0, x));
    y = fmin(1.0, fmax(0.0, y));
    BOOL queued = [self.bridge sendTouchSlot:slot phase:phase x:x y:y];
    if (phase == IKernelPanelTouchPhaseUp || phase == IKernelPanelTouchPhaseCancel ||
        (phase == IKernelPanelTouchPhaseDown && !queued)) {
        [_touchSlots removeObjectForKey:key];
        _occupiedSlots &= (uint16_t)~(1u << slot);
    }
}

- (void)touchesBegan:(NSSet<UITouch *> *)touches withEvent:(UIEvent *)event {
    (void)event;
    for (UITouch *touch in touches) [self sendTouch:touch phase:IKernelPanelTouchPhaseDown];
}
- (void)touchesMoved:(NSSet<UITouch *> *)touches withEvent:(UIEvent *)event {
    (void)event;
    for (UITouch *touch in touches) [self sendTouch:touch phase:IKernelPanelTouchPhaseMove];
}
- (void)touchesEnded:(NSSet<UITouch *> *)touches withEvent:(UIEvent *)event {
    (void)event;
    for (UITouch *touch in touches) [self sendTouch:touch phase:IKernelPanelTouchPhaseUp];
}
- (void)touchesCancelled:(NSSet<UITouch *> *)touches withEvent:(UIEvent *)event {
    (void)event;
    for (UITouch *touch in touches) [self sendTouch:touch phase:IKernelPanelTouchPhaseCancel];
}

@end

@implementation IKernelPanelBridge {
    int _socketFD;
    BOOL _started;
    BOOL _stopRequested;
    BOOL _connected;
    NSLock *_stateLock;
    NSLock *_writeLock;
    NSLock *_frameLock;
    dispatch_queue_t _readerQueue;
    dispatch_queue_t _writerQueue;
    IKernelPanelTouchQueue _pendingTouches;
    BOOL _touchDeliveryScheduled;
    BOOL _frameDeliveryScheduled;
    NSMutableData *_frameBuffers[4];
    BOOL _frameBufferInUse[4];
    NSData *_pendingFrame;
    uint32_t _pendingWidth;
    uint32_t _pendingHeight;
    uint32_t _pendingSequence;
    IKernelPanelDisplayView *_displayView;
}

- (instancetype)initWithConnectedSocket:(int)connectedSocket error:(NSError **)error {
    self = [super init];
    if (!self) return nil;
    _socketFD = -1;
    if (!NSThread.isMainThread) {
        if (error) *error = IKernelPanelError(EDEADLK, @"UIKit 面板视图必须在主线程创建。");
        return nil;
    }
    if (connectedSocket < 0 || fcntl(connectedSocket, F_GETFD) < 0) {
        if (error) *error = IKernelPanelError(errno ?: EBADF, @"Kernarium 返回的 panel fd 无效。");
        return nil;
    }
    int socketType = 0;
    socklen_t typeLength = sizeof(socketType);
    if (getsockopt(connectedSocket, SOL_SOCKET, SO_TYPE, &socketType, &typeLength) != 0 ||
        socketType != SOCK_STREAM) {
        if (error) *error = IKernelPanelError(errno ?: EPROTOTYPE,
                                               @"Kernarium panel fd 必须是 SOCK_STREAM。");
        return nil;
    }
#ifdef SO_NOSIGPIPE
    int noSignal = 1;
    if (setsockopt(connectedSocket, SOL_SOCKET, SO_NOSIGPIPE,
                   &noSignal, sizeof(noSignal)) != 0) {
        if (error) *error = IKernelPanelError(errno,
            @"无法为 Kernarium panel 禁止 SIGPIPE。");
        return nil;
    }
#endif
    int fileStatus = fcntl(connectedSocket, F_GETFL, 0);
    if (fileStatus < 0 || fcntl(connectedSocket, F_SETFL, fileStatus | O_NONBLOCK) != 0) {
        if (error) *error = IKernelPanelError(errno ?: EIO,
                                               @"无法将 Kernarium panel fd 设置为非阻塞。");
        return nil;
    }
    _socketFD = connectedSocket; // Adopt the fd only after successful validation.
    _stateLock = [NSLock new];
    _writeLock = [NSLock new];
    _frameLock = [NSLock new];
    _readerQueue = dispatch_queue_create("org.oldnewios.ikernel-panel-reader",
                                          DISPATCH_QUEUE_SERIAL);
    _writerQueue = dispatch_queue_create("org.oldnewios.ikernel-panel-writer",
                                          DISPATCH_QUEUE_SERIAL);
    _displayView = [[IKernelPanelDisplayView alloc] initWithFrame:CGRectZero];
    _displayView.bridge = self;
    return self;
}

- (UIView *)displayView { return _displayView; }

- (BOOL)isConnected {
    [_stateLock lock]; BOOL value = _connected && !_stopRequested; [_stateLock unlock];
    return value;
}

- (void)start {
    [_stateLock lock];
    if (_started || _stopRequested || _socketFD < 0) { [_stateLock unlock]; return; }
    _started = YES;
    _connected = YES;
    [_stateLock unlock];
    dispatch_async(dispatch_get_main_queue(), ^{
        if (self.connectionChanged) self.connectionChanged(YES, nil);
    });
    dispatch_async(_readerQueue, ^{ [self readServerPackets]; });
}

- (void)stop {
    [_stateLock lock];
    if (_stopRequested) { [_stateLock unlock]; return; }
    _stopRequested = YES;
    int fd = _socketFD;
    BOOL started = _started;
    _pendingTouches.count = 0;
    if (!started) _connected = NO;
    if (fd >= 0) shutdown(fd, SHUT_RDWR);
    [_stateLock unlock];
    if (!started) [self closeOwnedSocket:fd error:nil];
}

- (void)closeOwnedSocket:(int)fd error:(NSError *)error {
    [_stateLock lock];
    if (fd < 0 || _socketFD != fd) { [_stateLock unlock]; return; }
    _connected = NO;
    _pendingTouches.count = 0;
    shutdown(fd, SHUT_RDWR);
    [_stateLock unlock];
    [_writeLock lock];
    [_stateLock lock];
    BOOL owns = _socketFD == fd;
    if (owns) _socketFD = -1;
    [_stateLock unlock];
    if (owns) close(fd);
    [_writeLock unlock];
    if (owns) dispatch_async(dispatch_get_main_queue(), ^{
        if (self.connectionChanged) self.connectionChanged(NO, error);
    });
}

- (void)readServerPackets {
    [_stateLock lock]; int fd = _socketFD; [_stateLock unlock];
    if (fd < 0) return;
    NSError *terminalError = nil;
    while (YES) {
        uint8_t header[16];
        if (!IKernelPanelReadExact(fd, header, sizeof(header))) {
            [_stateLock lock]; BOOL stopped = _stopRequested; [_stateLock unlock];
            if (!stopped) terminalError = IKernelPanelError(errno ?: ECONNRESET,
                                                             @"iDroid hostlink 已断开。");
            break;
        }
        uint32_t magic = IKernelPanelReadLE32(header);
        uint32_t a = IKernelPanelReadLE32(header + 4);
        uint32_t b = IKernelPanelReadLE32(header + 8);
        uint32_t c = IKernelPanelReadLE32(header + 12);
        if (magic == IKernelPanelMagic('I','D','F','B')) {
            if (a == 0 || b == 0 || a > IKernelPanelMaximumDimension ||
                b > IKernelPanelMaximumDimension || (uint64_t)a * b * 4 > IKernelPanelMaximumFrameBytes) {
                terminalError = IKernelPanelError(EMSGSIZE, @"iDroid IDFB 尺寸超出上限。");
                break;
            }
            size_t byteCount = (size_t)a * (size_t)b * 4;
            NSMutableData *pixels = [self frameBufferWithLength:byteCount];
            if (!pixels || pixels.length != byteCount ||
                !IKernelPanelReadExact(fd, pixels.mutableBytes, byteCount)) {
                [self recycleFrameBuffer:pixels];
                terminalError = IKernelPanelError(errno ?: ENOMEM, @"读取 iDroid IDFB 像素失败。");
                break;
            }
            [self queueFrame:pixels width:a height:b sequence:c];
        } else if (magic == IKernelPanelMagic('I','D','P','W')) {
            BOOL on = a != 0;
            dispatch_async(dispatch_get_main_queue(), ^{
                if (self.powerStateChanged) self.powerStateChanged(on, b, c);
            });
        } else if (magic == IKernelPanelMagic('I','D','C','B')) {
            if (a == 0 || b == 0 || a > IKernelPanelMaximumDimension ||
                b > IKernelPanelMaximumDimension || (uint64_t)a * b * 4 > IKernelPanelMaximumFrameBytes ||
                !IKernelPanelDiscardExact(fd, (uint64_t)a * b * 4)) {
                terminalError = IKernelPanelError(EMSGSIZE, @"iDroid IDCB 游标图像无效或超限。");
                break;
            }
        } else if (magic == IKernelPanelMagic('I','D','C','X')) {
            if (!IKernelPanelDiscardExact(fd, 9 * sizeof(float))) {
                terminalError = IKernelPanelError(ECONNRESET, @"读取 iDroid IDCX 颜色矩阵失败。");
                break;
            }
        } else if (magic == IKernelPanelMagic('I','D','T','S') ||
                   magic == IKernelPanelMagic('I','D','K','L') ||
                   magic == IKernelPanelMagic('I','D','G','L') ||
                   magic == IKernelPanelMagic('I','D','G','C') ||
                   magic == IKernelPanelMagic('I','D','G','E') ||
                   magic == IKernelPanelMagic('I','D','G','V') ||
                   magic == IKernelPanelMagic('I','D','S','R') ||
                   magic == IKernelPanelMagic('I','D','C','P')) {
            // Known pinned 16-byte server notifications not needed for display/touch.
        } else {
            terminalError = IKernelPanelError(EPROTO, @"不支持的 iDroid hostlink server record。");
            break;
        }
    }
    [self closeOwnedSocket:fd error:terminalError];
}

- (nullable NSMutableData *)frameBufferWithLength:(NSUInteger)length {
    [_frameLock lock];
    for (NSUInteger index = 0; index < 4; ++index) {
        NSMutableData *buffer = _frameBuffers[index];
        if (buffer && !_frameBufferInUse[index]) {
            if (buffer.length != length) buffer.length = length;
            _frameBufferInUse[index] = YES;
            [_frameLock unlock];
            return buffer;
        }
    }
    for (NSUInteger index = 0; index < 4; ++index) {
        if (_frameBuffers[index]) continue;
        NSMutableData *buffer = [NSMutableData dataWithLength:length];
        if (buffer) {
            _frameBuffers[index] = buffer;
            _frameBufferInUse[index] = YES;
            [_frameLock unlock];
            return buffer;
        }
        break;
    }
    [_frameLock unlock];
    return [NSMutableData dataWithLength:length];
}

- (void)recycleFrameBuffer:(NSData *)pixels {
    if (!pixels) return;
    [_frameLock lock];
    for (NSUInteger index = 0; index < 4; ++index) {
        if (_frameBuffers[index] == pixels) {
            _frameBufferInUse[index] = NO;
            break;
        }
    }
    [_frameLock unlock];
}

- (void)queueFrame:(NSData *)pixels width:(uint32_t)width height:(uint32_t)height
          sequence:(uint32_t)sequence {
    [_frameLock lock];
    NSData *replaced = _pendingFrame;
    _pendingFrame = pixels;
    _pendingWidth = width;
    _pendingHeight = height;
    _pendingSequence = sequence;
    BOOL schedule = !_frameDeliveryScheduled;
    if (schedule) _frameDeliveryScheduled = YES;
    [_frameLock unlock];
    if (replaced) [self recycleFrameBuffer:replaced];
    if (!schedule) return;
    dispatch_async(dispatch_get_main_queue(), ^{
        [self->_frameLock lock];
        NSData *frame = self->_pendingFrame;
        uint32_t frameWidth = self->_pendingWidth;
        uint32_t frameHeight = self->_pendingHeight;
        uint32_t frameSequence = self->_pendingSequence;
        self->_pendingFrame = nil;
        self->_frameDeliveryScheduled = NO;
        [self->_frameLock unlock];
        if (!frame) return;
        [self->_stateLock lock];
        BOOL live = self->_connected && !self->_stopRequested;
        [self->_stateLock unlock];
        if (!live) {
            [self recycleFrameBuffer:frame];
            return;
        }
        if (![self->_displayView presentRGBA:frame width:frameWidth height:frameHeight]) {
            [self recycleFrameBuffer:frame];
            return;
        }
        if (self.frameReceived) {
            self.frameReceived(frameWidth, frameHeight, frameSequence);
        }
    });
}

- (BOOL)sendTouchSlot:(uint32_t)slot phase:(IKernelPanelTouchPhase)phase
                    x:(double)x y:(double)y {
    if (slot >= IKernelPanelMaximumContacts || phase > IKernelPanelTouchPhaseCancel ||
        !isfinite(x) || !isfinite(y) || x < 0 || x > 1 || y < 0 || y > 1) return NO;
    struct timespec now = {};
    if (clock_gettime(CLOCK_MONOTONIC, &now) != 0) return NO;
    uint64_t nanoseconds = (uint64_t)now.tv_sec * 1000000000ULL + (uint64_t)now.tv_nsec;
    float fx = (float)x, fy = (float)y;
    uint32_t xBits = 0, yBits = 0;
    memcpy(&xBits, &fx, sizeof(xBits)); memcpy(&yBits, &fy, sizeof(yBits));
    IKernelPanelTouchPacket packet = {};
    packet.slot = slot;
    packet.phase = phase;
    IKernelPanelWriteLE32(packet.bytes, IKernelPanelMagic('I','D','T','M'));
    IKernelPanelWriteLE64(packet.bytes + 4, nanoseconds);
    IKernelPanelWriteLE32(packet.bytes + 20, IKernelPanelMagic('I','D','T','C'));
    IKernelPanelWriteLE32(packet.bytes + 24, slot);
    IKernelPanelWriteLE32(packet.bytes + 28, (uint32_t)phase);
    IKernelPanelWriteLE32(packet.bytes + 32, xBits);
    IKernelPanelWriteLE32(packet.bytes + 36, yBits);

    [_stateLock lock];
    if (!_connected || _stopRequested) { [_stateLock unlock]; return NO; }
    BOOL queued = _pendingTouches.push(packet);
    BOOL schedule = queued && !_touchDeliveryScheduled;
    if (schedule) _touchDeliveryScheduled = YES;
    [_stateLock unlock];
    if (schedule) dispatch_async(_writerQueue, ^{ [self drainTouches]; });
    if (!queued && phase != IKernelPanelTouchPhaseMove) [self stop];
    return queued;
}

- (void)drainTouches {
    [_writeLock lock];
    for (;;) {
        IKernelPanelTouchPacket packet;
        [_stateLock lock];
        const int fd = _socketFD;
        BOOL live = fd >= 0 && _connected && !_stopRequested && _pendingTouches.pop(packet);
        if (!live) _touchDeliveryScheduled = NO;
        [_stateLock unlock];
        if (!live) break;
        if (!IKernelPanelWriteTouch(fd, packet)) {
            [self stop];
        }
    }
    [_writeLock unlock];
}

- (void)dealloc {
    [_stateLock lock];
    _stopRequested = YES;
    int fd = _socketFD;
    _socketFD = -1;
    _connected = NO;
    [_stateLock unlock];
    if (fd >= 0) {
        shutdown(fd, SHUT_RDWR);
        close(fd);
    }
}

@end
