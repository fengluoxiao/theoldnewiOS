// GPL-2.0-or-later. App-owned transfers; a view is only an observer.
#import <BackgroundTasks/BackgroundTasks.h>
#import "IPSWArchive.inc"
#import "IPSWTaskScheduler.inc"
#import "IPSWRequiredComponents.inc"
#import "IPSWRangeDownload.inc"
#import "IPSWLocalStage.inc"

static NSString * const IPSWChanged = @"IPSWTaskChanged";
static NSString * const IPSWSessionID = @"com.fengluoxiao.oldnewios.firmware.downloads";
static void IPSWPrepareAfterExtraction(NSDictionary *record);
static NSURL *IPSWLibrary(void) {
    NSURL *root = [DiagnosticDocuments() URLByAppendingPathComponent:@"FirmwareDownloads" isDirectory:YES];
    [NSFileManager.defaultManager createDirectoryAtURL:root withIntermediateDirectories:YES attributes:
        @{NSFileProtectionKey:NSFileProtectionCompleteUntilFirstUserAuthentication} error:nil];
    return root;
}
static BOOL AppleIPSWURL(NSURL *url) {
    NSSet *hosts = [NSSet setWithArray:@[@"secure-appldnld.apple.com", @"appldnld.apple.com",
        @"updates.cdn-apple.com", @"updates-http.cdn-apple.com", @"swcdn.apple.com"]];
    return [url.scheme.lowercaseString isEqual:@"https"] && [hosts containsObject:url.host.lowercaseString] &&
        !url.user && !url.password && (!url.port || url.port.integerValue == 443) && !url.fragment;
}
static NSArray<NSDictionary *> *IPSWRecords(void) {
    NSMutableArray *items = [NSMutableArray array];
    for (NSURL *folder in [NSFileManager.defaultManager contentsOfDirectoryAtURL:IPSWLibrary()
        includingPropertiesForKeys:nil options:NSDirectoryEnumerationSkipsHiddenFiles error:nil]) {
        if (![[NSUUID alloc] initWithUUIDString:folder.lastPathComponent]) continue;
        NSData *data = [NSData dataWithContentsOfURL:[folder URLByAppendingPathComponent:@"source.json"]];
        id record = data ? [NSJSONSerialization JSONObjectWithData:data options:0 error:nil] : nil;
        if ([record isKindOfClass:NSDictionary.class]) {
            NSMutableDictionary *item = [record mutableCopy]; item[@"folder"] = folder; [items addObject:item];
        }
    }
    return items;
}
static void SaveIPSWRecord(NSURL *folder, NSDictionary *record) {
    // IPSWRecords adds an in-memory folder URL to each persisted JSON record.
    // Never serialize that convenience field back to source.json.
    NSMutableDictionary *persisted = [record mutableCopy];
    [persisted removeObjectForKey:@"folder"];
    [[NSJSONSerialization dataWithJSONObject:persisted options:NSJSONWritingPrettyPrinted error:nil]
        writeToURL:[folder URLByAppendingPathComponent:@"source.json"] atomically:YES];
}
static BOOL IPSWIsComponentRecord(NSDictionary *record) {
    return [record[@"componentFetch"] isEqual:@YES] || [record[@"state"] isEqual:@"components-downloaded"] ||
        IPSWRequiredComponents(record).count > 0;
}

// This is a download receipt. Its contents never authorize boot.
static NSUInteger IPSWComponentReceiptRevision(NSDictionary *record, id value) {
    if (![value isKindOfClass:NSDictionary.class]) return 0;
    NSDictionary *receipt = value;
    id components = receipt[@"components"];
    if (![receipt[@"schema"] isEqual:@1] || ![receipt[@"bootable"] isEqual:@NO] ||
        ![components isKindOfClass:NSDictionary.class] || ![components count]) return 0;
    NSDictionary *identity = @{@"device":@"product", @"board":@"board", @"version":@"version", @"build":@"build"};
    for (NSString *field in identity) {
        id expected = record[field];
        if ([expected isKindOfClass:NSString.class] && [expected length] && ![receipt[identity[field]] isEqual:expected]) return 0;
    }
    id revision = receipt[@"stagingRevision"];
    if (!revision) return 1; // Earlier versions wrote this same schema without a staging revision.
    if (![revision isKindOfClass:NSNumber.class]) return 0;
    NSUInteger number = [revision unsignedIntegerValue];
    id manifestHash = receipt[@"manifestSHA256"];
    id personalization = receipt[@"personalizationRequiredComponents"];
    if (number < IPSWRangeManifestHashRevision || ![revision isEqual:@(number)] ||
        ![manifestHash isKindOfClass:NSString.class] || [manifestHash length] != 64 ||
        ![personalization isKindOfClass:NSArray.class] || ![receipt[@"appleBootAuthorizationVerified"] isEqual:@NO]) return 0;
    NSCharacterSet *hex = [NSCharacterSet characterSetWithCharactersInString:@"0123456789abcdefABCDEF"];
    if ([manifestHash rangeOfCharacterFromSet:hex.invertedSet].location != NSNotFound) return 0;
    for (id name in personalization)
        if (![name isKindOfClass:NSString.class] || ![name length] || !components[name]) return 0;
    if (number >= 3) for (id item in [components allValues])
        if (!IPSWRangeReceiptEntryHasCRC(item)) return 0;
    return number;
}

static NSDictionary *IPSWReadStagedComponents(NSDictionary *record) {
    NSURL *folder = record[@"folder"];
    NSURL *url = [folder URLByAppendingPathComponent:@"modern-components.json"];
    NSFileManager *files = NSFileManager.defaultManager;
    NSDictionary *attributes = [files attributesOfItemAtPath:url.path error:nil];
    if (![attributes[NSFileType] isEqual:NSFileTypeRegular] || [attributes[NSFileSize] unsignedLongLongValue] > 1024 * 1024) return nil;
    NSData *data = [NSData dataWithContentsOfURL:url];
    id value = data ? [NSJSONSerialization JSONObjectWithData:data options:0 error:nil] : nil;
    if (!IPSWComponentReceiptRevision(record, value)) return nil;
    NSDictionary *receipt = value;
    NSURL *components = [folder URLByAppendingPathComponent:@"components" isDirectory:YES];
    if ([receipt[@"stagingRevision"] unsignedIntegerValue] >= IPSWRangeManifestHashRevision) {
        NSURL *manifestURL = [components URLByAppendingPathComponent:@"BuildManifest.plist"];
        NSDictionary *manifestAttributes = [files attributesOfItemAtPath:manifestURL.path error:nil];
        unsigned long long manifestBytes = [manifestAttributes[NSFileSize] unsignedLongLongValue];
        NSData *manifest = [manifestAttributes[NSFileType] isEqual:NSFileTypeRegular] &&
            manifestBytes > 0 && manifestBytes <= 16ull * 1024 * 1024
            ? [NSData dataWithContentsOfURL:manifestURL] : nil;
        if (!manifest || ![IPSWRangeSHA256(manifest.bytes, manifest.length) isEqual:receipt[@"manifestSHA256"]]) return nil;
    }
    for (id item in [receipt[@"components"] allValues]) {
        if (![item isKindOfClass:NSDictionary.class]) return nil;
        id name = item[@"file"], size = item[@"bytes"];
        if (![name isKindOfClass:NSString.class] || ![name isEqual:IPSWRangeSafeFileName(name)] ||
            ![size isKindOfClass:NSNumber.class] || [size longLongValue] <= 0) return nil;
        NSURL *component = [components URLByAppendingPathComponent:name];
        NSDictionary *file = [files attributesOfItemAtPath:component.path error:nil];
        if (![file[NSFileType] isEqual:NSFileTypeRegular] || ![file[NSFileSize] isEqual:size]) return nil;
    }
    return receipt;
}

static NSString *IPSWByteProgress(NSString *phase, uint64_t done, uint64_t total) {
    NSString *amount = [NSByteCountFormatter stringFromByteCount:done countStyle:NSByteCountFormatterCountStyleFile];
    return total ? [NSString stringWithFormat:@"%@ %.1f%%\n%@ / %@", phase, 100.0 * done / total, amount,
        [NSByteCountFormatter stringFromByteCount:total countStyle:NSByteCountFormatterCountStyleFile]] :
        [NSString stringWithFormat:@"%@ %@", phase, amount];
}

@interface IPSWTaskManager : NSObject <NSURLSessionDownloadDelegate>
@property(nonatomic) NSURLSession *session;
@property(nonatomic) NSURLSessionDownloadTask *download;
@property(nonatomic) NSURL *folder;
@property(nonatomic) NSMutableDictionary *record;
@property(nonatomic) NSString *message;
@property(nonatomic) double fraction;
@property(nonatomic) BOOL busy;
@property(nonatomic) BOOL restoring;
@property(nonatomic) BOOL processing;
@property(atomic) BOOL canceled;
@property(atomic) BOOL interrupted;
@property(nonatomic) NSString *generation;
@property(nonatomic) NSString *continuedID;
@property(nonatomic) BOOL continuedRegistered;
@property(nonatomic) BOOL processingRegistered;
@property(nonatomic) BGTask *permission;
@property(nonatomic) UIBackgroundTaskIdentifier bridge;
@property(nonatomic, copy) void (^sessionCompletion)(void);
@property(nonatomic) BOOL sessionEventsFinished;
@property(nonatomic) NSTimeInterval lastDownloadUpdate;
+ (instancetype)shared;
- (void)beginDownload:(NSDictionary *)metadata;
- (void)beginComponentDownload:(NSDictionary *)metadata;
- (void)extractRecord:(NSDictionary *)record;
- (void)importURL:(NSURL *)source;
- (void)cancel;
- (BOOL)restoreCompletedComponentStage:(NSDictionary *)item;
@end

@implementation IPSWTaskManager
+ (instancetype)shared {
    static IPSWTaskManager *manager; static dispatch_once_t once;
    dispatch_once(&once, ^{ manager = [IPSWTaskManager new]; }); return manager;
}
- (instancetype)init {
    if (!(self = [super init])) return nil;
    _bridge = UIBackgroundTaskInvalid; _busy = _restoring = YES;
    _message = @"正在恢复下载任务…";
    __weak typeof(self) weak = self;
    for (NSString *identifier in @[IPSWProcessingID, IPSWContinuedID]) {
        BOOL registered = IPSWRegister((id<IPSWScheduling>)BGTaskScheduler.sharedScheduler, identifier, ^(BGTask *task) { [weak receivePermission:task]; });
        if ([identifier isEqual:IPSWContinuedID]) self.continuedRegistered = registered; else self.processingRegistered = registered;
        fprintf(stderr, "[IPSW-BACKGROUND] registration=%s accepted=%d\n", identifier.UTF8String, registered);
    }
    [NSNotificationCenter.defaultCenter addObserver:self selector:@selector(foreground)
        name:UIApplicationDidBecomeActiveNotification object:nil];
    NSURLSessionConfiguration *config = [NSURLSessionConfiguration backgroundSessionConfigurationWithIdentifier:IPSWSessionID];
    config.discretionary = NO; config.sessionSendsLaunchEvents = YES; config.waitsForConnectivity = YES;
    config.timeoutIntervalForRequest = 60; config.timeoutIntervalForResource = 7 * 24 * 3600;
    _session = [NSURLSession sessionWithConfiguration:config delegate:self delegateQueue:NSOperationQueue.mainQueue];
    [_session getAllTasksWithCompletionHandler:^(NSArray<__kindof NSURLSessionTask *> *tasks) {
        dispatch_async(dispatch_get_main_queue(), ^{
            for (NSURLSessionTask *task in tasks) {
                NSDictionary *match = nil;
                for (NSDictionary *item in IPSWRecords()) if ([[item[@"folder"] lastPathComponent] isEqual:task.taskDescription]) { match = item; break; }
                if (task.state == NSURLSessionTaskStateCompleted) continue;
                if (task == weak.download) continue;
                if (!match || weak.download || weak.processing || ![task isKindOfClass:NSURLSessionDownloadTask.class]) { [task cancel]; continue; }
                [weak adopt:match]; weak.download = (NSURLSessionDownloadTask *)task;
                weak.busy = YES; [task resume];
                [weak publish:IPSWByteProgress(@"下载中", MAX(0, task.countOfBytesReceived), MAX(0, task.countOfBytesExpectedToReceive)) fraction:0];
            }
            weak.restoring = NO;
            if (!weak.download && !weak.processing) { weak.busy = NO; [weak publish:@"IPSW 从苹果 CDN 下载，支持后台传输。" fraction:0]; [weak resumePending]; }
            else [weak notify];
        });
    }];
    return self;
}
- (void)notify { [NSNotificationCenter.defaultCenter postNotificationName:IPSWChanged object:self]; }
- (void)publish:(NSString *)message fraction:(double)fraction {
    self.message = message; self.fraction = fmax(0, fmin(1, fraction));
    if ([self.permission isKindOfClass:BGContinuedProcessingTask.class]) {
        BGContinuedProcessingTask *task = (BGContinuedProcessingTask *)self.permission;
        // Component transfer progress is per current component. Keep it in a
        // bounded subrange so one member reaching 100% never signals overall
        // package completion before all members and the receipt are checked.
        NSString *phase = self.record[@"state"];
        BOOL components = IPSWIsComponentRecord(self.record);
        int64_t completed = (int64_t)((components ? .1 + self.fraction * .35 :
            [phase isEqual:@"verifying"] ? .1 + self.fraction * .2 :
            [phase isEqual:@"importing"] ? self.fraction * .1 : .3 + self.fraction * .7) * 10000);
        task.progress.totalUnitCount = 10000;
        task.progress.completedUnitCount = MAX(task.progress.completedUnitCount, completed);
        [task updateTitle:@"处理 IPSW" subtitle:[message componentsSeparatedByString:@"\n"].firstObject];
    }
    [self notify];
}
- (void)adopt:(NSDictionary *)item {
    self.folder = item[@"folder"]; self.record = [item mutableCopy]; [self.record removeObjectForKey:@"folder"];
    self.generation = NSUUID.UUID.UUIDString; self.canceled = self.interrupted = NO;
}
- (void)saveState:(NSString *)state {
    self.record[@"state"] = state; SaveIPSWRecord(self.folder, self.record);
    [self notify];
}
- (void)scheduleRecovery {
    BGProcessingTaskRequest *request = [[BGProcessingTaskRequest alloc] initWithIdentifier:IPSWProcessingID];
    request.requiresExternalPower = NO; request.requiresNetworkConnectivity = NO;
    NSError *error = nil;
    if (!IPSWSubmit((id<IPSWScheduling>)BGTaskScheduler.sharedScheduler,request,IPSWProcessingID,self.processingRegistered,&error))
        fprintf(stderr, "[IPSW-BACKGROUND] recovery=%s\n", error.description.UTF8String);
}
- (void)beginPermission {
    if (self.permission || self.bridge != UIBackgroundTaskInvalid) return;
    __weak typeof(self) weak = self;
    self.bridge = [UIApplication.sharedApplication beginBackgroundTaskWithName:@"IPSW verification and extraction" expirationHandler:^{
        if (!weak.permission) weak.interrupted = YES;
        [weak endBridge];
    }];
    [self scheduleRecovery];
    if (self.continuedRegistered && UIApplication.sharedApplication.applicationState == UIApplicationStateActive) {
        self.continuedID = IPSWContinuedID;
        BGContinuedProcessingTaskRequest *request = [[BGContinuedProcessingTaskRequest alloc]
            initWithIdentifier:self.continuedID title:@"处理 IPSW" subtitle:@"校验并解压固件"];
        request.strategy = BGContinuedProcessingTaskRequestSubmissionStrategyQueue;
        NSError *error = nil;
        if (!IPSWSubmit((id<IPSWScheduling>)BGTaskScheduler.sharedScheduler,request,IPSWContinuedID,self.continuedRegistered,&error))
            fprintf(stderr, "[IPSW-BACKGROUND] continued=%s\n", error.description.UTF8String);
    }
}
- (void)endBridge {
    if (self.bridge == UIBackgroundTaskInvalid) return;
    UIBackgroundTaskIdentifier token = self.bridge; self.bridge = UIBackgroundTaskInvalid;
    [UIApplication.sharedApplication endBackgroundTask:token];
}
- (void)receivePermission:(BGTask *)task {
    if ([task isKindOfClass:BGContinuedProcessingTask.class] && ![task.identifier isEqual:self.continuedID]) {
        [task setTaskCompletedWithSuccess:YES]; return;
    }
    if (self.permission) { [task setTaskCompletedWithSuccess:NO]; return; }
    self.permission = task;
    __weak typeof(self) weak = self; __weak BGTask *weakTask = task;
    if ([task isKindOfClass:BGContinuedProcessingTask.class]) {
        NSProgress *progress = [(BGContinuedProcessingTask *)task progress];
        progress.cancellable = YES;
        progress.cancellationHandler = ^{ weak.canceled = YES; };
    }
    task.expirationHandler = ^{ dispatch_async(dispatch_get_main_queue(), ^{
        if (weak.permission == weakTask) { weak.interrupted = YES; if (!weak.processing) [weak endPermission:NO]; }
    }); };
    [self endBridge];
    if (!self.busy && !self.restoring) [self resumePending];
    if (!self.processing && !self.restoring) [self endPermission:YES];
    else [self publish:self.message fraction:self.fraction];
}
- (void)endPermission:(BOOL)success {
    [self.permission setTaskCompletedWithSuccess:success]; self.permission = nil;
    if (self.continuedID) [BGTaskScheduler.sharedScheduler cancelTaskRequestWithIdentifier:self.continuedID];
    self.continuedID = nil; [self endBridge];
}
- (void)foreground {
    if (!self.busy && !self.restoring) [self resumePending];
}
- (BOOL)restoreCompletedComponentStage:(NSDictionary *)item {
    // A process kill can happen after the receipt and all component files have
    // been committed but before source.json receives components-downloaded.
    // Replaying that local fact is deterministic and offline; it never turns
    // the receipt into a boot authorization.
    if (![item[@"resumeAutomatically"] boolValue] ||
        ![@[@"range-fetching", @"paused"] containsObject:item[@"state"]]) return NO;
    NSDictionary *receipt = IPSWReadStagedComponents(item);
    NSUInteger revision = IPSWComponentReceiptRevision(item, receipt);
    if (!receipt || revision != IPSWRangeStagingRevision) return NO;
    NSURL *folder = item[@"folder"];
    NSMutableDictionary *restored = [item mutableCopy];
    [self adopt:item]; self.busy = self.processing = YES; [self beginPermission];
    NSString *generation = self.generation;
    [self publish:@"正在后台复核已暂存组件…" fraction:0];
    dispatch_async(dispatch_get_global_queue(QOS_CLASS_UTILITY, 0), ^{
        BOOL valid = IPSWRangeVerifyReceiptPayload(folder, item, receipt,
            ^BOOL { return self.canceled || self.interrupted; }, ^(NSString *name, uint64_t done, uint64_t total) {
                [self update:generation phase:[NSString stringWithFormat:@"复核 %@", name] done:done total:total];
            });
        dispatch_async(dispatch_get_main_queue(), ^{
            if (![generation isEqual:self.generation]) return;
            self.processing = self.busy = NO;
            if (valid && !self.canceled && !self.interrupted) {
                restored[@"componentStagingRevision"] = @(revision);
                restored[@"resumeAutomatically"] = @NO;
                restored[@"state"] = @"components-downloaded";
                [restored removeObjectForKey:@"componentDownloadError"];
                [restored removeObjectForKey:@"componentDownloadCanceled"];
                [restored removeObjectForKey:@"folder"];
                self.record = restored;
                SaveIPSWRecord(folder, restored);
                [self endPermission:YES];
                [self publish:@"已在后台复核暂存组件；Apple 启动授权仍未验证。" fraction:1];
                [NSNotificationCenter.defaultCenter postNotificationName:@"FirmwareSourcesChanged" object:nil];
            } else if (!self.canceled && !self.interrupted && [restored[@"componentFetch"] boolValue]) {
                [self beginComponentDownload:restored];
            } else {
                [self finish:Failure(self.canceled ? @"组件复核已取消；原有 IPSW 和暂存数据已保留。" :
                    self.interrupted ? @"组件复核被系统暂停；将于下次获准时继续。" : @"暂存组件复核失败；可重新校验并补齐。")];
            }
        });
    });
    return YES;
}
- (void)resumePending {
    for (NSDictionary *item in IPSWRecords()) {
        if (![item[@"resumeAutomatically"] boolValue] || ![@[@"downloaded", @"verifying", @"extracting", @"paused", @"range-fetching"] containsObject:item[@"state"]]) continue;
        if (IPSWHasLocalArchive(item)) {
            [self extractRecord:item];
            return;
        }
        if ([self restoreCompletedComponentStage:item]) return;
        if (IPSWRequiredComponents(item).count && [item[@"componentFetch"] boolValue]) { [self beginComponentDownload:item]; return; }
    }
    if (self.permission) [self endPermission:YES];
}
- (void)finish:(NSError *)error {
    BOOL paused = error && self.interrupted && !self.canceled;
    BOOL components = [self.record[@"componentFetch"] isEqual:@YES];
    self.processing = self.busy = NO; self.download = nil;
    if (error) {
        self.record[@"resumeAutomatically"] = @(paused);
        if (components && self.canceled) self.record[@"componentDownloadCanceled"] = @YES;
        else if (components && !paused) self.record[@"componentDownloadError"] = error.localizedDescription;
        [self saveState:paused ? @"paused" : @"incomplete"];
    }
    [self endPermission:!error];
    if (paused) [self scheduleRecovery];
    else [BGTaskScheduler.sharedScheduler cancelTaskRequestWithIdentifier:IPSWProcessingID];
    NSString *successMessage = components
        ? ([self.record[@"componentPlan"] isEqual:IPSWCompactLinuxComponentPlan]
            ? @"compact Apple 三件输入已校验并保存，正在继续启动底层 Linux。"
            : @"官方组件已通过 ZIP 校验并保存到手机。当前版本暂不支持启动此系统。")
        : @"解压完成 · 清单已校验。点击已下载固件查看设备准备状态。";
    NSString *failureMessage = components && self.canceled
        ? @"已取消组件下载，下载进度已保留。" : error.localizedDescription;
    [self publish:paused ? @"系统暂停了后台处理；IPSW 组件已保留，将在后台获准或返回应用后恢复。" :
        error ? failureMessage : successMessage fraction:error ? self.fraction : 1];
    [NSNotificationCenter.defaultCenter postNotificationName:@"FirmwareSourcesChanged" object:nil];
}
- (void)beginDownload:(NSDictionary *)metadata {
    if (self.busy) return;
    if (IPSWRequiredComponents(metadata).count) { [self beginComponentDownload:metadata]; return; }
    NSURL *url = [NSURL URLWithString:metadata[@"url"] ?: @""];
    if (!AppleIPSWURL(url) || ![url.path.pathExtension.lowercaseString isEqual:@"ipsw"]) {
        [self publish:@"请输入苹果 CDN 的 HTTPS IPSW 链接" fraction:0]; return;
    }
    NSMutableDictionary *item = [metadata mutableCopy];
    NSURL *folder = item[@"folder"];
    if (!folder) {
        folder = [IPSWLibrary() URLByAppendingPathComponent:NSUUID.UUID.UUIDString isDirectory:YES];
        NSError *error = nil;
        if (![NSFileManager.defaultManager createDirectoryAtURL:folder withIntermediateDirectories:NO attributes:nil error:&error]) {
            [self publish:error.localizedDescription fraction:0]; return;
        }
    }
    item[@"folder"] = folder; [self adopt:item]; self.busy = YES;
    NSArray *required = IPSWRequiredComponents(self.record);
    if (required.count) self.record[@"requiredComponents"] = required;
    self.record[@"resumeAutomatically"] = @YES; [self saveState:@"downloading"];
    NSData *resume = [NSData dataWithContentsOfURL:[folder URLByAppendingPathComponent:@"download.resume"]];
    self.download = resume ? [self.session downloadTaskWithResumeData:resume] : [self.session downloadTaskWithURL:url];
    self.download.taskDescription = folder.lastPathComponent;
    [self publish:@"正在从苹果服务器下载…" fraction:0]; [self.download resume];
}
- (void)beginComponentDownload:(NSDictionary *)metadata {
    if (self.busy) return;
    // A catalog record may already own a complete imported IPSW. Route it
    // through the ordinary verifier instead of issuing a component request.
    if (IPSWHasLocalArchive(metadata)) {
        [self extractRecord:metadata];
        return;
    }
    NSURL *url = [NSURL URLWithString:metadata[@"url"] ?: @""];
    if (!IPSWRangeAppleURL(url)) { [self publish:@"IPSW 组件下载只接受 Apple CDN HTTPS 地址" fraction:0]; return; }
    NSMutableDictionary *item = [metadata mutableCopy];
    NSURL *folder = item[@"folder"];
    if (!folder) {
        folder = [IPSWLibrary() URLByAppendingPathComponent:NSUUID.UUID.UUIDString isDirectory:YES]; NSError *createError = nil;
        if (![NSFileManager.defaultManager createDirectoryAtURL:folder withIntermediateDirectories:NO attributes:nil error:&createError]) { [self publish:createError.localizedDescription ?: @"无法创建 IPSW 组件目录" fraction:0]; return; }
    }
    item[@"folder"] = folder; item[@"componentFetch"] = @YES; item[@"requiredComponents"] = IPSWRequiredComponents(item);
    item[@"componentAttemptedRevision"] = @(IPSWRangeStagingRevision);
    [item removeObjectForKey:@"componentDownloadError"];
    [item removeObjectForKey:@"componentDownloadCanceled"];
    [self adopt:item]; self.busy = self.processing = YES; self.record[@"resumeAutomatically"] = @YES; [self saveState:@"range-fetching"];
    BOOL hasPreviousReceipt = IPSWReadStagedComponents(item) != nil;
    [self beginPermission]; [self publish:hasPreviousReceipt ? @"正在检查缓存并补齐官方组件…" : @"正在读取苹果恢复清单并检查下载缓存…" fraction:0];
    NSDictionary *requestRecord = self.record.copy; NSURL *requestFolder = self.folder; NSString *generation = self.generation;
    dispatch_async(dispatch_get_global_queue(QOS_CLASS_UTILITY, 0), ^{
        NSError *error = nil;
        NSDictionary *receipt = IPSWRangeDownloadComponents(requestRecord, requestFolder, ^BOOL { return self.canceled || self.interrupted; }, ^(NSString *phase, uint64_t done, uint64_t total) {
            dispatch_async(dispatch_get_main_queue(), ^{
                if (![generation isEqual:self.generation] || !self.busy || self.canceled || self.interrupted) return;
                NSString *label = [NSString stringWithFormat:@"当前组件传输：%@", phase];
                [self publish:IPSWByteProgress(label, done, total) fraction:total ? (double)done / total : 0];
            });
        }, &error);
        dispatch_async(dispatch_get_main_queue(), ^{
            if (![generation isEqual:self.generation]) return;
            self.processing = NO;
            NSUInteger revision = IPSWComponentReceiptRevision(requestRecord, receipt);
            NSError *problem = error;
            if (!problem && revision != IPSWRangeStagingRevision)
                problem = Failure(self.canceled || self.interrupted ? @"IPSW 组件下载已停止；已完成分块会保留以便续传。" :
                    @"IPSW 组件校验未完成，未生成有效的下载记录。可以重试并继续使用已保存的数据。");
            if (!problem) {
                self.record[@"componentStagingRevision"] = @(revision);
                self.record[@"resumeAutomatically"] = @NO;
                [self saveState:@"components-downloaded"];
            }
            [self finish:problem];
        });
    });
}
- (void)URLSession:(NSURLSession *)session task:(NSURLSessionTask *)task willPerformHTTPRedirection:(NSHTTPURLResponse *)response
        newRequest:(NSURLRequest *)request completionHandler:(void (^)(NSURLRequest *))completionHandler {
    completionHandler(AppleIPSWURL(request.URL) ? request : nil);
}
- (BOOL)ownsDownload:(NSURLSessionDownloadTask *)task {
    if (self.download == task) return YES;
    // A restored session may deliver completion before getAllTasks returns.
    if (!self.restoring || self.download || self.processing) return NO;
    for (NSDictionary *item in IPSWRecords()) {
        if ([[item[@"folder"] lastPathComponent] isEqual:task.taskDescription]) {
            [self adopt:item]; self.download = task; self.busy = YES; return YES;
        }
    }
    return NO;
}
- (void)URLSession:(NSURLSession *)session downloadTask:(NSURLSessionDownloadTask *)task didWriteData:(int64_t)bytes
        totalBytesWritten:(int64_t)done totalBytesExpectedToWrite:(int64_t)total {
    if (![self ownsDownload:task]) return;
    if (done > (INT64_C(8) << 30)) { [self cancel]; return; }
    NSTimeInterval now = NSDate.timeIntervalSinceReferenceDate;
    if (now - self.lastDownloadUpdate < .2 && done != total) return; self.lastDownloadUpdate = now;
    [self publish:IPSWByteProgress(@"下载中", MAX(0, done), MAX(0, total)) fraction:total > 0 ? (double)done / total : 0];
}
- (void)URLSession:(NSURLSession *)session downloadTask:(NSURLSessionDownloadTask *)task didFinishDownloadingToURL:(NSURL *)location {
    if (![self ownsDownload:task]) return;
    NSHTTPURLResponse *response = (NSHTTPURLResponse *)task.response; NSError *error = nil;
    if (![response isKindOfClass:NSHTTPURLResponse.class] || (response.statusCode != 200 && response.statusCode != 206) || !AppleIPSWURL(response.URL))
        error = Failure(@"苹果服务器返回了无效的下载响应");
    else [NSFileManager.defaultManager moveItemAtURL:location toURL:[self.folder URLByAppendingPathComponent:@"firmware.ipsw"] error:&error];
    self.download = nil;
    if (error) [self finish:error];
    else { [self saveState:@"downloaded"]; [self processArchive]; }
}
- (void)URLSession:(NSURLSession *)session task:(NSURLSessionTask *)task didCompleteWithError:(NSError *)error {
    if (!error || ![self ownsDownload:(NSURLSessionDownloadTask *)task]) return;
    NSData *resume = error.userInfo[NSURLSessionDownloadTaskResumeData];
    if (resume) [resume writeToURL:[self.folder URLByAppendingPathComponent:@"download.resume"] atomically:YES];
    [self finish:error];
}
- (void)URLSessionDidFinishEventsForBackgroundURLSession:(NSURLSession *)session {
    self.sessionEventsFinished = YES;
    if (self.sessionCompletion) { void (^done)(void) = self.sessionCompletion; self.sessionCompletion = nil; self.sessionEventsFinished = NO; done(); }
}
- (void)cancel {
    if (!self.busy || self.restoring) return;
    self.canceled = YES;
    if (self.download) [self.download cancel];
    [self publish:@"正在停止，已下载的文件会保留…" fraction:self.fraction];
}
- (void)extractRecord:(NSDictionary *)record {
    if (self.busy) return;
    [self adopt:record]; self.busy = YES; self.record[@"resumeAutomatically"] = @YES; [self processArchive];
}
- (void)update:(NSString *)generation phase:(NSString *)phase done:(uint64_t)done total:(uint64_t)total {
    dispatch_async(dispatch_get_main_queue(), ^{
        if (![generation isEqual:self.generation] || !self.busy) return;
        [self publish:IPSWByteProgress(phase, done, total) fraction:total ? (double)done / total : 0];
    });
}
- (void)processArchive {
    if (self.processing) return;
    self.processing = YES; [self saveState:@"verifying"];
    [self publish:@"正在校验 IPSW 0%…" fraction:0];
    [self beginPermission];
    NSURL *folder = self.folder; NSDictionary *metadata = self.record.copy; NSString *generation = self.generation;
    dispatch_async(dispatch_get_global_queue(QOS_CLASS_UTILITY, 0), ^{
        NSURL *archive = [folder URLByAppendingPathComponent:@"firmware.ipsw"]; NSError *error = nil;
        uint64_t total = [[NSFileManager.defaultManager attributesOfItemAtPath:archive.path error:&error] fileSize];
        FILE *file = error ? NULL : fopen(archive.fileSystemRepresentation, "rb");
        CC_SHA256_CTX hash; CC_SHA256_Init(&hash); uint8_t *buffer = malloc(1024 * 1024); uint64_t bytes = 0;
        if (!file || !buffer) error = error ?: Failure(@"无法读取下载的 IPSW");
        NSTimeInterval last = 0;
        while (!error && !self.canceled && !self.interrupted) {
            size_t length = fread(buffer, 1, 1024 * 1024, file);
            if (!length) { if (ferror(file)) error = Failure(@"读取 IPSW 失败"); break; }
            CC_SHA256_Update(&hash, buffer, (CC_LONG)length); bytes += length;
            NSTimeInterval now = NSDate.timeIntervalSinceReferenceDate;
            if (now - last >= .2 || bytes == total) { last = now; [self update:generation phase:@"校验中" done:bytes total:total]; }
        }
        if (file) fclose(file); free(buffer);
        unsigned char digest[CC_SHA256_DIGEST_LENGTH]; CC_SHA256_Final(digest, &hash);
        NSMutableString *sha = [NSMutableString stringWithCapacity:64];
        for (unsigned i = 0; i < sizeof(digest); i++) [sha appendFormat:@"%02x", digest[i]];
        if (!error && (self.canceled || self.interrupted)) error = Failure(@"处理已停止，IPSW 文件已保留");
        if (!error && ((metadata[@"sha256"] && ![metadata[@"sha256"] isEqual:sha]) ||
            (metadata[@"size"] && [metadata[@"size"] unsignedLongLongValue] != bytes))) error = Failure(@"IPSW 大小或 SHA256 与目录记录不符");
        if (!error) {
            // A modern complete IPSW uses the same bounded BuildManifest,
            // member, CRC and AEA-metadata checks as selective CDN staging.
            // The local route runs before bulk extraction so the user does
            // not need to assemble a second five-file package. An old
            // iPhoneOS/iOS archive returns a clean no-op and remains on the
            // legacy extraction/preparation route below.
            NSDictionary *resolved = nil; NSError *localError = nil;
            NSDictionary *localReceipt = IPSWStageLocalArchive(archive, metadata, folder, nil,
                ^BOOL { return self.canceled || self.interrupted; }, ^(NSString *phase, uint64_t done, uint64_t count) {
                    [self update:generation phase:phase done:done total:count];
                }, &resolved, &localError);
            if (localReceipt || localError) {
                dispatch_async(dispatch_get_main_queue(), ^{
                    if (localReceipt && !self.canceled && !self.interrupted) {
                        for (NSString *key in @[@"name", @"device", @"board", @"version", @"build", @"profile", @"components", @"url"])
                            if (resolved[key]) self.record[key] = resolved[key];
                        self.record[@"componentFetch"] = @YES;
                        self.record[@"componentSource"] = @"local-ipsw";
                        self.record[@"componentStagingRevision"] = @(IPSWRangeStagingRevision);
                        self.record[@"resumeAutomatically"] = @NO;
                        [self saveState:@"components-downloaded"];
                        self.processing = NO;
                        [self finish:nil];
                    } else {
                        self.processing = NO;
                        [self finish:localError ?: Failure(@"本地 IPSW 处理已停止；原始文件已保留")];
                    }
                });
                return;
            }
            dispatch_async(dispatch_get_main_queue(), ^{
                self.record[@"downloadSHA256"] = sha; [self saveState:@"extracting"];
                [self publish:@"正在读取 IPSW 解压目录…" fraction:0];
            });
            // Only remove our own abandoned staging directories, never a published extraction.
            for (NSURL *entry in [NSFileManager.defaultManager contentsOfDirectoryAtURL:folder includingPropertiesForKeys:nil options:0 error:nil]) {
                NSString *name = entry.lastPathComponent;
                if ([name hasPrefix:@".extract-"] && [[NSUUID alloc] initWithUUIDString:[name substringFromIndex:9]])
                    [NSFileManager.defaultManager removeItemAtURL:entry error:nil];
            }
            NSURL *staging = [folder URLByAppendingPathComponent:[@".extract-" stringByAppendingString:NSUUID.UUID.UUIDString] isDirectory:YES];
            __block NSTimeInterval lastProgress = 0;
            BOOL ok = ExtractIPSW(archive, staging, ^BOOL { return self.canceled || self.interrupted; }, ^(uint64_t done, uint64_t count) {
                NSTimeInterval now = NSDate.timeIntervalSinceReferenceDate;
                if (now - lastProgress < .2 && done && done != count) return; lastProgress = now;
                [self update:generation phase:@"解压中" done:done total:count];
            }, &error);
            if (ok && ![NSFileManager.defaultManager moveItemAtURL:staging toURL:[folder URLByAppendingPathComponent:@"extracted"] error:&error])
                [NSFileManager.defaultManager removeItemAtURL:staging error:nil];
        }
        dispatch_async(dispatch_get_main_queue(), ^{
            if (!error) { self.record[@"resumeAutomatically"] = @NO; [self saveState:@"extracted"]; }
            [self finish:error];
            if(!error) {NSMutableDictionary *ready=self.record.mutableCopy;ready[@"folder"]=self.folder;IPSWPrepareAfterExtraction(ready);}
        });
    });
}
- (void)importURL:(NSURL *)source {
    if (self.busy) return;
    NSURL *folder = [IPSWLibrary() URLByAppendingPathComponent:NSUUID.UUID.UUIDString isDirectory:YES];
    [self adopt:@{@"folder":folder, @"name":source.lastPathComponent, @"state":@"importing", @"resumeAutomatically":@YES}];
    NSError *directoryError = nil;
    if (![NSFileManager.defaultManager createDirectoryAtURL:folder withIntermediateDirectories:NO attributes:nil error:&directoryError]) {
        [self publish:directoryError.localizedDescription fraction:0]; return;
    }
    [self saveState:@"importing"];
    self.busy = YES; self.processing = YES; [self beginPermission]; [self publish:@"正在导入 IPSW…" fraction:0];
    dispatch_async(dispatch_get_global_queue(QOS_CLASS_UTILITY, 0), ^{
        BOOL access = [source startAccessingSecurityScopedResource]; NSError *error = nil;
        NSFileCoordinator *coordinator = [[NSFileCoordinator alloc] initWithFilePresenter:nil]; __block NSError *copyError = nil;
        [coordinator coordinateReadingItemAtURL:source options:0 error:&error byAccessor:^(NSURL *readable) {
            NSURL *partial = [folder URLByAppendingPathComponent:@"firmware.importing"];
            __block NSTimeInterval last = 0;
            BOOL ok = CopyIPSWFile(readable, partial, ^BOOL { return self.canceled || self.interrupted; }, ^(uint64_t done,uint64_t total) {
                NSTimeInterval now = NSDate.timeIntervalSinceReferenceDate;
                if (now-last < .2 && done != total) return; last = now;
                [self update:self.generation phase:@"导入中" done:done total:total];
            }, &copyError);
            if (ok) [NSFileManager.defaultManager moveItemAtURL:partial toURL:[folder URLByAppendingPathComponent:@"firmware.ipsw"] error:&copyError];
        }];
        if (access) [source stopAccessingSecurityScopedResource]; error = error ?: copyError;
        dispatch_async(dispatch_get_main_queue(), ^{
            self.processing = NO;
            if (!error) [self saveState:@"downloaded"];
            if (error || self.canceled || self.interrupted) [self finish:error ?: Failure(@"导入已停止，已复制的文件保留")];
            else [self processArchive];
        });
    });
}
@end
