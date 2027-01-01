// GPL-2.0-or-later. External StikDebug acquisition for native JIT backends.
// This coordinator only confirms debugger attachment. Each backend prepares
// its own JIT region and detaches the debugger before guest execution.
#ifndef ONFW_STIKDEBUG_HANDSHAKE_INC
#define ONFW_STIKDEBUG_HANDSHAKE_INC

#import <CoreFoundation/CoreFoundation.h>
#import <dlfcn.h>
#import <sys/proc.h>
#import <sys/sysctl.h>
#import <unistd.h>

static NSString * const ONFStikDebugErrorDomain =
    @"com.fengluoxiao.oldnewios.firmware.stikdebug";
static NSString * const ONFStikDebugScriptResource = @"idroidmony-jit";
static NSString * const ONFStikDebugFallbackScriptName = @"universal.js";
static const unsigned int ONFCSOpsStatus = 0;
static const unsigned int ONFCSFlagDebugged = 0x10000000;

typedef CFTypeRef (*ONFSecTaskCreateFromSelfFunction)(CFAllocatorRef);
typedef CFTypeRef (*ONFSecTaskCopyValueForEntitlementFunction)(
    CFTypeRef, CFStringRef, CFErrorRef *);

static BOOL ONFStikDebugHasGetTaskAllow(void)
{
    static dispatch_once_t once;
    static void *securityHandle;
    static ONFSecTaskCreateFromSelfFunction createTask;
    static ONFSecTaskCopyValueForEntitlementFunction copyEntitlement;
    dispatch_once(&once, ^{
        securityHandle = dlopen(
            "/System/Library/Frameworks/Security.framework/Security",
            RTLD_LAZY | RTLD_LOCAL);
        if (!securityHandle) return;
        createTask = (ONFSecTaskCreateFromSelfFunction)dlsym(
            securityHandle, "SecTaskCreateFromSelf");
        copyEntitlement = (ONFSecTaskCopyValueForEntitlementFunction)dlsym(
            securityHandle, "SecTaskCopyValueForEntitlement");
    });
    if (!createTask || !copyEntitlement) return NO;

    CFTypeRef task = createTask(kCFAllocatorDefault);
    if (!task) return NO;
    CFTypeRef value = copyEntitlement(task, CFSTR("get-task-allow"), NULL);
    BOOL allowed = value && CFGetTypeID(value) == CFBooleanGetTypeID() &&
        CFBooleanGetValue((CFBooleanRef)value);
    if (value) CFRelease(value);
    CFRelease(task);
    return allowed;
}

static BOOL ONFStikDebugDebuggerAttached(void)
{
    extern int csops(pid_t, unsigned int, void *, size_t);
    unsigned int flags = 0;
    if (csops(getpid(), ONFCSOpsStatus, &flags, sizeof(flags)) == 0 &&
        (flags & ONFCSFlagDebugged) != 0) return YES;

    // Keep the process tracing bit as a fallback for iOS 16-era debugger
    // paths. This reports attachment only, never QEMU/JIT readiness.
    struct kinfo_proc info;
    memset(&info, 0, sizeof(info));
    int mib[4] = {CTL_KERN, KERN_PROC, KERN_PROC_PID, getpid()};
    size_t length = sizeof(info);
    if (sysctl(mib, 4, &info, &length, NULL, 0) != 0) return NO;
    return (info.kp_proc.p_flag & P_TRACED) != 0;
}

static BOOL ONFStikDebugSupportsURL(void)
{
    return [NSProcessInfo.processInfo isOperatingSystemAtLeastVersion:
        (NSOperatingSystemVersion){17, 4, 0}];
}

static NSError *ONFStikDebugFailure(NSInteger code, NSString *message, NSString *reason)
{
    NSMutableDictionary *details = [@{NSLocalizedDescriptionKey: message} mutableCopy];
    if (reason.length) details[NSLocalizedFailureReasonErrorKey] = reason;
    return [NSError errorWithDomain:ONFStikDebugErrorDomain code:code userInfo:details];
}

static NSString *ONFStikDebugBase64URLString(NSData *data)
{
    NSString *encoded = [data base64EncodedStringWithOptions:0];
    encoded = [encoded stringByReplacingOccurrencesOfString:@"+" withString:@"-"];
    encoded = [encoded stringByReplacingOccurrencesOfString:@"/" withString:@"_"];
    return [encoded stringByReplacingOccurrencesOfString:@"=" withString:@""];
}

static NSData *ONFStikDebugBundledScript(void)
{
    NSString *path = [NSBundle.mainBundle
        pathForResource:ONFStikDebugScriptResource ofType:@"js"];
    return path.length ? [NSData dataWithContentsOfFile:path] : nil;
}

@interface ONFStikDebugHandshake : NSObject
@property(nonatomic) dispatch_source_t timer;
@property(nonatomic) id activeObserver;
@property(nonatomic, copy) void (^completion)(BOOL attached, NSError *error);
@property(nonatomic) CFTimeInterval deadline;
@property(nonatomic) NSUInteger generation;
@property(nonatomic) BOOL pending;
- (NSUInteger)beginWaitWithCompletion:(void (^)(BOOL attached, NSError *error))completion;
- (void)requestJITWithCompletion:(void (^)(BOOL attached, NSError *error))completion;
@end

@implementation ONFStikDebugHandshake
- (instancetype)init
{
    if (!(self = [super init])) return nil;
    __weak typeof(self) weakSelf = self;
    self.activeObserver = [NSNotificationCenter.defaultCenter
        addObserverForName:UIApplicationDidBecomeActiveNotification object:nil
        queue:NSOperationQueue.mainQueue usingBlock:^(__unused NSNotification *note) {
            [weakSelf poll];
        }];
    return self;
}
- (void)dealloc
{
    if (self.activeObserver) [NSNotificationCenter.defaultCenter removeObserver:self.activeObserver];
    if (self.timer) { dispatch_source_cancel(self.timer); self.timer = nil; }
}
- (void)finish:(BOOL)attached error:(NSError *)error generation:(NSUInteger)generation
{
    if (!self.pending || generation != self.generation) return;
    self.pending = NO;
    if (self.timer) { dispatch_source_cancel(self.timer); self.timer = nil; }
    void (^completion)(BOOL, NSError *) = self.completion;
    self.completion = nil;
    if (completion) completion(attached, error);
}
- (NSUInteger)beginWaitWithCompletion:(void (^)(BOOL attached, NSError *error))completion
{
    self.pending = YES; self.generation++;
    NSUInteger generation = self.generation;
    self.completion = [completion copy];
    self.deadline = CACurrentMediaTime() + 60.0;
    self.timer = dispatch_source_create(DISPATCH_SOURCE_TYPE_TIMER, 0, 0,
        dispatch_get_main_queue());
    dispatch_source_set_timer(self.timer, dispatch_time(DISPATCH_TIME_NOW, 0),
        NSEC_PER_SEC / 4, NSEC_PER_MSEC * 50);
    __weak typeof(self) weakSelf = self;
    dispatch_source_set_event_handler(self.timer, ^{
        if (weakSelf.generation == generation) [weakSelf poll];
    });
    dispatch_resume(self.timer);
    return generation;
}
- (void)requestJITWithCompletion:(void (^)(BOOL attached, NSError *error))completion
{
    NSAssert(NSThread.isMainThread, @"JIT requests are initiated on the main thread");
    if (!ONFStikDebugHasGetTaskAllow()) {
        completion(NO, ONFStikDebugFailure(1,
            @"当前安装缺少 get-task-allow，StikDebug 无法附加",
            @"请使用保留 get-task-allow=true 的签名方式重新安装"));
        return;
    }
    if (self.pending) {
        completion(NO, ONFStikDebugFailure(2, @"已有一个 StikDebug 请求正在等待", nil));
        return;
    }
    NSString *bundleID = NSBundle.mainBundle.bundleIdentifier;
    if (!bundleID.length) {
        completion(NO, ONFStikDebugFailure(3, @"无法确定宿主 bundle ID", nil));
        return;
    }
    if (!ONFStikDebugSupportsURL()) {
        // StikDebug's URL handoff starts at iOS 17.4. iOS 16/17.0-17.3 can
        // still use AltJIT or another external debugger with get-task-allow;
        // wait for that attachment without opening an unsupported URL.
        NSUInteger generation = [self beginWaitWithCompletion:completion];
        (void)generation;
        return;
    }
    NSURLComponents *components = [NSURLComponents new];
    components.scheme = @"stikdebug";
    components.host = @"enable-jit";
    NSMutableArray<NSURLQueryItem *> *queryItems = [@[
        [NSURLQueryItem queryItemWithName:@"bundle-id" value:bundleID],
        [NSURLQueryItem queryItemWithName:@"pid" value:[NSString stringWithFormat:@"%d", getpid()]],
    ] mutableCopy];
    NSData *scriptData = ONFStikDebugBundledScript();
    if (scriptData.length) {
        [queryItems addObject:[NSURLQueryItem queryItemWithName:@"script-data"
            value:ONFStikDebugBase64URLString(scriptData)]];
    }
    // Keep the named universal script as a compatibility fallback for older
    // StikDebug builds that do not understand inline script-data.
    [queryItems addObject:[NSURLQueryItem queryItemWithName:@"script-name"
        value:ONFStikDebugFallbackScriptName]];
    components.queryItems = queryItems;
    NSURL *url = components.URL;
    if (!url) {
        completion(NO, ONFStikDebugFailure(4, @"无法生成 StikDebug 请求 URL", nil));
        return;
    }

    NSUInteger generation = [self beginWaitWithCompletion:completion];
    __weak typeof(self) weakSelf = self;

    // `opened == YES` means only that iOS accepted this request. poll() still
    // requires a live debugger attachment before the QEMU backend may start.
    [UIApplication.sharedApplication openURL:url options:@{}
        completionHandler:^(BOOL opened) {
            if (opened) return;
            dispatch_async(dispatch_get_main_queue(), ^{
                [weakSelf finish:NO error:ONFStikDebugFailure(5,
                    @"无法打开 StikDebug",
                    @"请安装 StikDebug 并检查 LocalDevVPN 配对连接")
                    generation:generation];
            });
        }];
}
- (void)poll
{
    if (!self.pending) return;
    NSUInteger generation = self.generation;
    if (CACurrentMediaTime() >= self.deadline) {
        BOOL supportsStikDebug = [NSProcessInfo.processInfo
            isOperatingSystemAtLeastVersion:(NSOperatingSystemVersion){17, 4, 0}];
        [self finish:NO error:ONFStikDebugFailure(6,
            supportsStikDebug ? @"等待 StikDebug 附加超时" : @"等待外部调试器附加超时",
            supportsStikDebug
                ? @"客体未启动，指令尚未执行；请确认 StikDebug 配对及内置 JIT 脚本后重试"
                : @"iOS 16–17.3 不支持 StikDebug URL；请用 AltJIT 或其他外部调试器附加后重试")
            generation:generation];
        return;
    }
    if (UIApplication.sharedApplication.applicationState != UIApplicationStateActive ||
        !ONFStikDebugDebuggerAttached()) return;

    // This is the debugger gate only. Each backend allocates/prepares its
    // actual code buffer and reports readiness after the bundled script handled
    // the prepare+detach breakpoints. No placeholder JIT memory is allocated here.
    [self finish:YES error:nil generation:generation];
}
@end

#endif
