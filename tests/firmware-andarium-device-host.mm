// SPDX-License-Identifier: GPL-2.0-or-later
// Development app entry point for the embedded Android device smoke test.
// Clicking Start is the only path into the runtime. No Apple firmware is loaded.
#import <MetalKit/MetalKit.h>
#import <UIKit/UIKit.h>
#import "AndariumRuntime.h"
#include <cmath>

@interface AndariumDeviceScreen : UIView
@property(nonatomic, getter=isActive) BOOL active;
- (BOOL)attachRuntime:(id<ONFGuestRuntimeBackend>)runtime;
- (void)detachRuntime;
- (void)cancelTouches;
@end

@implementation AndariumDeviceScreen {
    id<ONFGuestRuntimeBackend> _runtime;
    MTKView *_renderer;
    CGSize _raster;
    CGSize _measured;
    CGFloat _measuredScale;
    CGRect _screen;
    NSMutableDictionary<NSValue *, NSNumber *> *_slots;
}

- (instancetype)initWithFrame:(CGRect)frame {
    if ((self = [super initWithFrame:frame])) {
        self.backgroundColor = UIColor.blackColor;
        self.multipleTouchEnabled = YES;
        self.clipsToBounds = YES;
        _slots = [NSMutableDictionary dictionary];
    }
    return self;
}

- (BOOL)attachRuntime:(id<ONFGuestRuntimeBackend>)runtime {
    if (_runtime || ![runtime respondsToSelector:@selector(nativeDisplayView)] ||
        ![runtime respondsToSelector:@selector(nativeGuestDisplaySize)] ||
        ![runtime respondsToSelector:@selector(nativeDisplayViewDidLayout:)]) return NO;
    UIView *view = [runtime nativeDisplayView];
    CGSize size = [runtime nativeGuestDisplaySize];
    if (![view isKindOfClass:MTKView.class] || view.superview ||
        !std::isfinite(size.width) || size.width <= 0 ||
        !std::isfinite(size.height) || size.height <= 0) return NO;
    _runtime = runtime;
    _raster = size;
    _renderer = (MTKView *)view;
    _renderer.userInteractionEnabled = NO;
    _renderer.accessibilityElementsHidden = YES;
    [self addSubview:_renderer];
    [self setNeedsLayout];
    return YES;
}

- (void)detachRuntime {
    [self cancelTouches];
    [_renderer removeFromSuperview];
    _renderer = nil;
    _runtime = nil;
    _screen = CGRectZero;
    _measured = CGSizeZero;
    _measuredScale = 0;
}

- (void)setActive:(BOOL)active {
    if (_active == active) return;
    _active = active;
    if (active) [self setNeedsLayout];
    else [self cancelTouches];
}

- (void)didMoveToWindow {
    [super didMoveToWindow];
    if (self.window) [self setNeedsLayout];
    else {
        _measured = CGSizeZero;
        _measuredScale = 0;
        [self cancelTouches];
    }
}

- (void)layoutSubviews {
    [super layoutSubviews];
    if (!_renderer) return;
    CGRect bounds = self.bounds;
    CGFloat scale = std::fmin(bounds.size.width / _raster.width, bounds.size.height / _raster.height);
    CGSize size = CGSizeMake(_raster.width * scale, _raster.height * scale);
    _screen = CGRectMake(CGRectGetMidX(bounds) - size.width / 2,
                         CGRectGetMidY(bounds) - size.height / 2, size.width, size.height);
    _renderer.frame = _screen;
    [_renderer layoutIfNeeded];
    CGSize measured = _renderer.bounds.size;
    CGFloat contentScale = _renderer.contentScaleFactor;
    if (CGRectIsEmpty(_screen) || !self.window || _renderer.window != self.window ||
        !std::isfinite(measured.width) || measured.width <= 0 ||
        !std::isfinite(measured.height) || measured.height <= 0 ||
        !std::isfinite(contentScale) || contentScale <= 0) {
        _measured = CGSizeZero;
        _measuredScale = 0;
        [self cancelTouches];
        return;
    }
    if (!self.isActive || (CGSizeEqualToSize(measured, _measured) && contentScale == _measuredScale)) return;
    _measured = measured;
    _measuredScale = contentScale;
    [_runtime nativeDisplayViewDidLayout:_renderer];
}

- (void)cancelTouches {
    NSArray<NSNumber *> *slots = _slots.allValues;
    [_slots removeAllObjects];
    for (NSNumber *slot in slots)
        [_runtime touchSlot:slot.unsignedIntValue action:ONFGuestTouchActionCancel normalizedX:0 normalizedY:0];
}

- (void)sendTouches:(NSSet<UITouch *> *)touches action:(ONFGuestTouchAction)action {
    if (action == ONFGuestTouchActionCancel || !self.isActive || ![_runtime isReady] ||
        !self.window || _renderer.window != self.window || CGRectIsEmpty(_screen)) {
        [self cancelTouches];
        return;
    }
    for (UITouch *touch in touches) {
        NSValue *key = [NSValue valueWithNonretainedObject:touch];
        NSNumber *slot = _slots[key];
        CGPoint p = [touch locationInView:self];
        if (action == ONFGuestTouchActionBegin) {
            if (slot || !CGRectContainsPoint(_screen, p)) continue;
            NSArray<NSNumber *> *used = _slots.allValues;
            for (NSInteger i = 0; i < _runtime.maximumContacts; i++) {
                if (![used containsObject:@(i)]) { slot = @(i); break; }
            }
        }
        if (!slot) continue;
        double x = std::fmin(1.0, std::fmax(0.0, (p.x - _screen.origin.x) / _screen.size.width));
        double y = std::fmin(1.0, std::fmax(0.0, (p.y - _screen.origin.y) / _screen.size.height));
        BOOL accepted = [_runtime touchSlot:slot.unsignedIntValue action:action normalizedX:x normalizedY:y];
        if (action == ONFGuestTouchActionBegin && accepted) _slots[key] = slot;
        if (action == ONFGuestTouchActionEnd) [_slots removeObjectForKey:key];
    }
}
- (void)touchesBegan:(NSSet<UITouch *> *)touches withEvent:(UIEvent *)event {
    [self sendTouches:touches action:ONFGuestTouchActionBegin];
}
- (void)touchesMoved:(NSSet<UITouch *> *)touches withEvent:(UIEvent *)event {
    [self sendTouches:touches action:ONFGuestTouchActionMove];
}
- (void)touchesEnded:(NSSet<UITouch *> *)touches withEvent:(UIEvent *)event {
    [self sendTouches:touches action:ONFGuestTouchActionEnd];
}
- (void)touchesCancelled:(NSSet<UITouch *> *)touches withEvent:(UIEvent *)event {
    [self sendTouches:touches action:ONFGuestTouchActionCancel];
}
@end

@interface AndariumDeviceController : UIViewController
- (void)setSceneActive:(BOOL)active;
- (void)observeState:(ONFGuestRuntimeState)state from:(id<ONFGuestRuntimeBackend>)runtime;
- (void)runtimeStopped:(id<ONFGuestRuntimeBackend>)runtime error:(NSError *)error;
- (void)stop;
@end

@implementation AndariumDeviceController {
    AndariumDeviceScreen *_screen;
    UILabel *_status;
    UIButton *_start;
    UIButton *_stop;
    id<ONFGuestRuntimeBackend> _runtime;
    BOOL _sceneActive;
    BOOL _pauseAccepted;
    BOOL _stopRequested;
}

- (void)viewDidLoad {
    [super viewDidLoad];
    self.view.backgroundColor = UIColor.systemBackgroundColor;
    UILabel *title = [UILabel new];
    title.text = @"Andarium · Android 真机验证";
    title.font = [UIFont preferredFontForTextStyle:UIFontTextStyleHeadline];
    title.numberOfLines = 0;
    _status = [UILabel new];
    _status.text = @"点击启动后，观察 Android 桌面并实际操作一次。";
    _status.font = [UIFont preferredFontForTextStyle:UIFontTextStyleFootnote];
    _status.numberOfLines = 0;
    _start = [UIButton buttonWithType:UIButtonTypeSystem];
    [_start setTitle:@"启动 Android" forState:UIControlStateNormal];
    [_start addTarget:self action:@selector(start) forControlEvents:UIControlEventTouchUpInside];
    _stop = [UIButton buttonWithType:UIButtonTypeSystem];
    [_stop setTitle:@"停止会话" forState:UIControlStateNormal];
    [_stop addTarget:self action:@selector(stop) forControlEvents:UIControlEventTouchUpInside];
    _stop.enabled = NO;
    UIStackView *controls = [[UIStackView alloc] initWithArrangedSubviews:@[_start, _stop]];
    controls.distribution = UIStackViewDistributionFillEqually;
    [controls.heightAnchor constraintGreaterThanOrEqualToConstant:44].active = YES;
    _screen = [[AndariumDeviceScreen alloc] initWithFrame:CGRectZero];
    UIStackView *stack = [[UIStackView alloc] initWithArrangedSubviews:@[title, _status, controls, _screen]];
    stack.axis = UILayoutConstraintAxisVertical;
    stack.spacing = 8;
    stack.translatesAutoresizingMaskIntoConstraints = NO;
    [self.view addSubview:stack];
    UILayoutGuide *safe = self.view.safeAreaLayoutGuide;
    [NSLayoutConstraint activateConstraints:@[
        [stack.leadingAnchor constraintEqualToAnchor:safe.leadingAnchor constant:12],
        [stack.trailingAnchor constraintEqualToAnchor:safe.trailingAnchor constant:-12],
        [stack.topAnchor constraintEqualToAnchor:safe.topAnchor constant:8],
        [stack.bottomAnchor constraintEqualToAnchor:safe.bottomAnchor constant:-8]
    ]];
}

- (void)synchronizeVisibility {
    _screen.active = _sceneActive && !_stopRequested;
    if (!_runtime || _stopRequested) return;
    if (!_sceneActive && !_pauseAccepted) {
        _pauseAccepted = [_runtime pause];
    } else if (_sceneActive && _pauseAccepted && [_runtime resume]) {
        _pauseAccepted = NO;
    }
}

- (void)setSceneActive:(BOOL)active {
    _sceneActive = active;
    [self synchronizeVisibility];
}

- (void)start {
    if (!_sceneActive || _runtime) return;
    NSError *error = nil;
    id<ONFGuestRuntimeBackend> runtime = ONFMakeEmbeddedAndariumRuntimeForValidation(&error);
    if (!runtime || ![_screen attachRuntime:runtime]) {
        _status.text = error.localizedDescription ?: @"内置 Android 无法提供显示视图。";
        return;
    }
    _runtime = runtime;
    _start.enabled = NO;
    _stop.enabled = YES;
    _status.text = @"正在准备 Android 显示和运行时…";
    __weak typeof(self) weakSelf = self;
    __weak id<ONFGuestRuntimeBackend> weakRuntime = runtime;
    runtime.stateChanged = ^(ONFGuestRuntimeState state) {
        AndariumDeviceController *controller = weakSelf;
        if (controller) [controller observeState:state from:weakRuntime];
    };
    runtime.stopped = ^(NSError *error) {
        AndariumDeviceController *controller = weakSelf;
        if (controller) [controller runtimeStopped:weakRuntime error:error];
    };
    [self synchronizeVisibility];
}

- (void)observeState:(ONFGuestRuntimeState)state from:(id<ONFGuestRuntimeBackend>)runtime {
    if (!runtime || runtime != _runtime || _stopRequested) return;
    if (state == ONFGuestRuntimeStateRunning) {
        _status.text = @"Android 已开始执行。请查看实际画面并操作一次。";
        [self synchronizeVisibility];
    }
}

- (void)stop {
    id<ONFGuestRuntimeBackend> runtime = _runtime;
    if (!runtime || _stopRequested) return;
    _stopRequested = YES;
    _stop.enabled = NO;
    _status.text = @"正在停止 Android 会话…";
    [self synchronizeVisibility];
    if ([runtime cancelPendingStart] || [runtime shutdown] || runtime != _runtime) return;
    _stopRequested = NO;
    _stop.enabled = YES;
    _status.text = @"停止请求未被接受，仍在等待运行时退出。";
    [self synchronizeVisibility];
}

- (void)runtimeStopped:(id<ONFGuestRuntimeBackend>)runtime error:(NSError *)error {
    if (!runtime || runtime != _runtime) return;
    [_screen detachRuntime];
    _runtime = nil;
    _pauseAccepted = _stopRequested = NO;
    _start.enabled = YES;
    _stop.enabled = NO;
    _status.text = error.localizedDescription ?: @"Android 会话已结束。";
}
@end

@interface AndariumDeviceScene : UIResponder <UIWindowSceneDelegate>
@property(nonatomic, strong) UIWindow *window;
@property(nonatomic, strong) AndariumDeviceController *controller;
@end

@implementation AndariumDeviceScene
- (void)scene:(UIScene *)scene willConnectToSession:(UISceneSession *)session
      options:(UISceneConnectionOptions *)options {
    if (![scene isKindOfClass:UIWindowScene.class]) return;
    self.controller = [AndariumDeviceController new];
    self.window = [[UIWindow alloc] initWithWindowScene:(UIWindowScene *)scene];
    self.window.rootViewController = self.controller;
    [self.window makeKeyAndVisible];
}
- (void)sceneDidBecomeActive:(UIScene *)scene { [self.controller setSceneActive:YES]; }
- (void)sceneWillResignActive:(UIScene *)scene { [self.controller setSceneActive:NO]; }
- (void)sceneDidDisconnect:(UIScene *)scene {
    [self.controller setSceneActive:NO];
    [self.controller stop];
    self.window = nil;
    self.controller = nil;
}
@end

@interface AndariumDeviceApplication : UIResponder <UIApplicationDelegate>
@end

@implementation AndariumDeviceApplication
- (UISceneConfiguration *)application:(UIApplication *)application
    configurationForConnectingSceneSession:(UISceneSession *)session
    options:(UISceneConnectionOptions *)options {
    UISceneConfiguration *configuration = [[UISceneConfiguration alloc]
        initWithName:@"AndariumDeviceValidation" sessionRole:session.role];
    configuration.delegateClass = AndariumDeviceScene.class;
    return configuration;
}
@end

int main(int argc, char *argv[]) {
    @autoreleasepool {
        return UIApplicationMain(argc, argv, nil, NSStringFromClass(AndariumDeviceApplication.class));
    }
}
