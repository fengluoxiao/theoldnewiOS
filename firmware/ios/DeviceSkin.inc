// GPL-2.0-or-later. Vector device enclosure; the screen remains guest pixels.
@interface FirmwareHardwareButton : UIControl
@property(nonatomic) CGRect cap;
@property(nonatomic) BOOL home;
@property(nonatomic) BOOL ring;
@end
@implementation FirmwareHardwareButton
- (void)setHighlighted:(BOOL)value { [super setHighlighted:value]; [self setNeedsDisplay]; }
- (void)drawRect:(CGRect)rect {
    UIColor *fill = self.highlighted ? [UIColor colorWithWhite:.28 alpha:1] : [UIColor colorWithWhite:.09 alpha:1];
    UIBezierPath *shape = [UIBezierPath bezierPathWithRoundedRect:self.cap cornerRadius:self.home ? self.cap.size.width / 2 : 3];
    [fill setFill]; [shape fill]; [[UIColor colorWithWhite:self.ring ? .65 : .32 alpha:1] setStroke];
    shape.lineWidth = self.home && self.ring ? 2 : 1; [shape stroke];
    if (self.home && !self.ring) {
        CGFloat side = self.cap.size.width * .28;
        UIBezierPath *glyph = [UIBezierPath bezierPathWithRoundedRect:CGRectMake(CGRectGetMidX(self.cap)-side/2,
            CGRectGetMidY(self.cap)-side/2, side, side) cornerRadius:side*.2];
        [[UIColor colorWithWhite:.7 alpha:1] setStroke]; glyph.lineWidth = 1; [glyph stroke];
    }
}
- (BOOL)accessibilityActivate {
    [self sendActionsForControlEvents:UIControlEventTouchDown];
    dispatch_after(dispatch_time(DISPATCH_TIME_NOW, 100*NSEC_PER_MSEC), dispatch_get_main_queue(), ^{
        [self sendActionsForControlEvents:UIControlEventTouchUpInside];
    }); return YES;
}
@end

@interface FirmwareDeviceSkin : UIView
@property(nonatomic) UIView *screen;
@property(nonatomic) NSArray<FirmwareHardwareButton *> *buttons;
@property(nonatomic) NSMutableIndexSet *held;
@property(nonatomic) CGRect enclosure;
@property(nonatomic) BOOL ipod;
@property(nonatomic) BOOL tablet;
@property(nonatomic) BOOL tall;
@property(nonatomic) BOOL flat;
@property(nonatomic) BOOL ring;
@property(nonatomic) CGFloat scale;
@property(nonatomic, copy) BOOL (^runtimeReady)(void);
@property(nonatomic, copy) void (^buttonHandler)(NSUInteger button, BOOL down);
- (instancetype)initWithScreen:(UIView *)screen machine:(NSString *)machine;
- (void)releaseButtons;
@end
@implementation FirmwareDeviceSkin
- (instancetype)initWithScreen:(UIView *)screen machine:(NSString *)machine {
    if (!(self = [super initWithFrame:CGRectZero])) return nil;
    self.backgroundColor = UIColor.clearColor; self.opaque = NO;
    self.ipod = [machine hasPrefix:@"iPod"]; self.tablet = [machine hasPrefix:@"iPad"];
    self.tall = [machine hasPrefix:@"iPhone-5"] || [machine hasPrefix:@"iPhone-6"];
    self.flat = self.tall || [machine hasPrefix:@"iPhone-4"];
    self.ring = [machine hasPrefix:@"iPhone-6"];
    self.screen = screen; [self addSubview:screen]; self.held = [NSMutableIndexSet indexSet];
    NSMutableArray *buttons = [NSMutableArray array];
    NSArray *labels = @[@"Home 键", @"锁屏 / 电源键", @"音量加", @"音量减"];
    for (NSInteger i = 0; i < 4; i++) {
        FirmwareHardwareButton *button = [FirmwareHardwareButton new]; button.tag = i;
        button.opaque = NO; button.home = i == QEMU_IOS_BUTTON_HOME; button.ring = self.ring;
        button.isAccessibilityElement = YES; button.accessibilityLabel = labels[i]; button.accessibilityTraits = UIAccessibilityTraitButton;
        [button addTarget:self action:@selector(buttonDown:) forControlEvents:UIControlEventTouchDown];
        [button addTarget:self action:@selector(buttonUp:) forControlEvents:
            UIControlEventTouchUpInside | UIControlEventTouchUpOutside | UIControlEventTouchCancel];
        [self addSubview:button]; [buttons addObject:button];
    }
    self.buttons = buttons;
    const QemuIosDeviceInfo *info = qemu_ios_device_info(machine.UTF8String);
    self.accessibilityLabel = info ? [NSString stringWithFormat:@"%s 设备外框", info->board] : @"设备外框";
    return self;
}
- (void)buttonDown:(FirmwareHardwareButton *)button {
    if (self.buttonHandler) {
        if ((self.runtimeReady && !self.runtimeReady()) || [self.held containsIndex:button.tag]) return;
        [self.held addIndex:button.tag]; self.buttonHandler((NSUInteger)button.tag, YES); return;
    }
    if (!qemu_ios_ui_ready() || qemu_ios_ui_paused() || [self.held containsIndex:button.tag]) return;
    [self.held addIndex:button.tag]; qemu_ios_ui_button((int)button.tag, true);
}
- (void)buttonUp:(FirmwareHardwareButton *)button {
    if (![self.held containsIndex:button.tag]) return;
    [self.held removeIndex:button.tag];
    if (self.buttonHandler) self.buttonHandler((NSUInteger)button.tag, NO);
    else qemu_ios_ui_button((int)button.tag, false);
}
- (void)releaseButtons {
    [self.held enumerateIndexesUsingBlock:^(NSUInteger index, BOOL *stop) {
        if (self.buttonHandler) self.buttonHandler(index, NO);
        else qemu_ios_ui_button((int)index, false);
    }];
    [self.held removeAllIndexes]; for (UIControl *button in self.buttons) button.highlighted = NO;
}
- (void)place:(NSInteger)index center:(CGPoint)center capSize:(CGSize)capSize {
    FirmwareHardwareButton *button = self.buttons[index];
    CGSize hit = CGSizeMake(fmax(44, capSize.width+10), fmax(44, capSize.height+10));
    CGRect frame = CGRectMake(center.x-hit.width/2, center.y-hit.height/2, hit.width, hit.height);
    if (index == QEMU_IOS_BUTTON_VOLUME_UP || index == QEMU_IOS_BUTTON_VOLUME_DOWN)
        frame.origin.x = fmin(frame.origin.x, CGRectGetMinX(self.screen.frame)-2-hit.width);
    if (index == QEMU_IOS_BUTTON_HOME) frame.origin.y = fmax(frame.origin.y,CGRectGetMaxY(self.screen.frame)+2);
    button.frame = frame;
    button.cap = CGRectMake(center.x-frame.origin.x-capSize.width/2, center.y-frame.origin.y-capSize.height/2, capSize.width, capSize.height);
    [button setNeedsDisplay];
}
- (void)layoutSubviews {
    [super layoutSubviews];
    CGFloat w = self.tablet ? 600 : 360;
    CGFloat h = self.tablet ? 800 : self.tall ? 742 : self.ipod ? 640 : 670;
    CGFloat s = fmax(0, fmin((self.bounds.size.width-40)/w, (self.bounds.size.height-32)/h)); self.scale = s;
    CGRect body = CGRectMake((self.bounds.size.width-w*s)/2, (self.bounds.size.height-h*s)/2, w*s, h*s);
    self.enclosure = body;
    CGFloat screenWidth = self.tablet ? 536 : 320;
    CGFloat screenHeight = self.tablet ? 714 : self.tall ? 568 : 480;
    CGFloat top = self.tablet ? 40 : self.ipod ? 70 : self.tall ? 84 : 85;
    self.screen.frame = CGRectMake(body.origin.x+(w-screenWidth)*s/2, body.origin.y+top*s, screenWidth*s, screenHeight*s);
    CGFloat homeY = top+screenHeight+(h-top-screenHeight)/2;
    [self place:QEMU_IOS_BUTTON_HOME center:CGPointMake(CGRectGetMidX(body), body.origin.y+homeY*s) capSize:CGSizeMake(48*s,48*s)];
    [self place:QEMU_IOS_BUTTON_POWER center:CGPointMake(body.origin.x+(w-75)*s, body.origin.y-2*s) capSize:CGSizeMake(52*s,5*s)];
    [self place:QEMU_IOS_BUTTON_VOLUME_UP center:CGPointMake(body.origin.x-2*s,body.origin.y+145*s) capSize:CGSizeMake(5*s,30*s)];
    [self place:QEMU_IOS_BUTTON_VOLUME_DOWN center:CGPointMake(body.origin.x-2*s,body.origin.y+198*s) capSize:CGSizeMake(5*s,30*s)];
    [self setNeedsDisplay];
}
- (void)drawRect:(CGRect)rect {
    CGFloat s = self.scale; CGRect body = self.enclosure; if (s <= 0) return;
    CGFloat radius = (self.flat ? 36 : 48)*s;
    UIBezierPath *edge = [UIBezierPath bezierPathWithRoundedRect:body cornerRadius:radius];
    [[UIColor colorWithWhite:.65 alpha:1] setFill]; [edge fill];
    CGContextRef context = UIGraphicsGetCurrentContext(); CGContextSaveGState(context);
    UIBezierPath *front = [UIBezierPath bezierPathWithRoundedRect:CGRectInset(body,2*s,2*s) cornerRadius:radius-2*s];
    [front addClip];
    CGColorSpaceRef color = CGColorSpaceCreateDeviceRGB();
    CGFloat stops[] = {.11,.12,.14,1, .025,.028,.035,1, .075,.08,.09,1}; CGFloat locations[] = {0,.5,1};
    CGGradientRef gradient = CGGradientCreateWithColorComponents(color,stops,locations,3);
    CGContextDrawLinearGradient(context,gradient,CGPointMake(body.origin.x,body.origin.y),CGPointMake(CGRectGetMaxX(body),CGRectGetMaxY(body)),0);
    CGGradientRelease(gradient); CGColorSpaceRelease(color); CGContextRestoreGState(context);
    [[UIColor blackColor] setFill]; [[UIBezierPath bezierPathWithRoundedRect:CGRectInset(self.screen.frame,-5*s,-5*s) cornerRadius:4*s] fill];
    if (!self.ipod && !self.tablet) {
        CGRect speaker = CGRectMake(CGRectGetMidX(body)-28*s,body.origin.y+37*s,56*s,6*s);
        [[UIColor colorWithWhite:.25 alpha:1] setFill]; [[UIBezierPath bezierPathWithRoundedRect:speaker cornerRadius:3*s] fill];
        if (self.flat) [[UIBezierPath bezierPathWithOvalInRect:CGRectMake(speaker.origin.x-22*s,speaker.origin.y-1*s,8*s,8*s)] fill];
    }
}
@end
