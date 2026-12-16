// GPL-2.0-or-later. Durable host/engine logs and the existing Tailscale receiver protocol.
static NSURL *DiagnosticDocuments(void) {
    return [NSFileManager.defaultManager URLsForDirectory:NSDocumentDirectory inDomains:NSUserDomainMask].firstObject;
}
static NSURL *LaunchMarker(void) { return [DiagnosticDocuments() URLByAppendingPathComponent:@"Firmware-launch-in-progress.txt"]; }
static BOOL PreviousLaunchInterrupted;
static NSString *DiagnosticTail(NSURL *url) {
    FILE *file = fopen(url.path.fileSystemRepresentation, "rb");
    if (!file) return @"(无日志)";
    if (fseeko(file, 0, SEEK_END)) { fclose(file); return @"(无法读取日志)"; }
    off_t size = ftello(file);
    if (size < 0) { fclose(file); return @"(无法读取日志大小)"; }
    size_t count = (size_t)MIN((uint64_t)size, UINT64_C(65536));
    fseeko(file, size - (off_t)count, SEEK_SET);
    NSMutableData *data = [NSMutableData dataWithLength:count];
    data.length = fread(data.mutableBytes, 1, count, file); fclose(file);
    return [[NSString alloc] initWithData:data encoding:NSUTF8StringEncoding] ?: [[NSString alloc] initWithData:data encoding:NSISOLatin1StringEncoding] ?: @"";
}
static void DiagnosticException(NSException *exception) {
    fprintf(stderr, "[HOST-EXCEPTION] %s: %s\n%s\n", exception.name.UTF8String,
            exception.reason.UTF8String, [exception.callStackSymbols componentsJoinedByString:@"\n"].UTF8String);
    fflush(stderr);
}
static void DiagnosticsStart(void) {
    NSFileManager *fm = NSFileManager.defaultManager;
    NSURL *root = DiagnosticDocuments();
    [fm createDirectoryAtURL:root withIntermediateDirectories:YES attributes:nil error:nil];
    PreviousLaunchInterrupted = [fm fileExistsAtPath:LaunchMarker().path];
    NSURL *current = [root URLByAppendingPathComponent:@"Firmware-host.log"];
    NSURL *previous = [root URLByAppendingPathComponent:@"Firmware-host-previous.log"];
    if ([fm fileExistsAtPath:current.path]) {
        [fm removeItemAtURL:previous error:nil];
        [fm moveItemAtURL:current toURL:previous error:nil];
    }
    freopen(current.path.fileSystemRepresentation, "a", stdout);
    freopen(current.path.fileSystemRepresentation, "a", stderr);
    setvbuf(stdout, NULL, _IOLBF, 0); setvbuf(stderr, NULL, _IOLBF, 0);
    NSSetUncaughtExceptionHandler(DiagnosticException);
    fprintf(stderr, "[HOST-START] iOS=%s previous-launch-incomplete=%d physical-memory=%llu\n",
            UIDevice.currentDevice.systemVersion.UTF8String, PreviousLaunchInterrupted,
            (unsigned long long)NSProcessInfo.processInfo.physicalMemory);
}
static NSString *FirmwareDiagnosticReport(void) {
    NSMutableString *report = [NSMutableString stringWithFormat:@"OldNewiOS firmware diagnostics\nTime: %@\nPrevious launch interrupted: %d\n",
        [NSDate date], PreviousLaunchInterrupted];
    NSURL *build = [NSBundle.mainBundle URLForResource:@"build" withExtension:@"json"];
    if (build) [report appendFormat:@"\nBUILD\n%@\n", [NSString stringWithContentsOfURL:build encoding:NSUTF8StringEncoding error:nil]];
    for (NSString *name in @[@"Firmware-host-previous.log", @"Firmware-host.log"]) {
        [report appendFormat:@"\n===== %@ =====\n%@\n", name, DiagnosticTail([DiagnosticDocuments() URLByAppendingPathComponent:name])];
    }
    // Keep old 8d920fc per-instance logs: these may already contain the actual
    // error that exited before the host had a diagnostic screen.
    NSMutableArray<NSURL *> *logs = [NSMutableArray array];
    for (NSURL *folder in [NSFileManager.defaultManager contentsOfDirectoryAtURL:Library() includingPropertiesForKeys:nil options:0 error:nil]) {
        NSURL *url = [folder URLByAppendingPathComponent:@"runtime.log"];
        if ([NSFileManager.defaultManager fileExistsAtPath:url.path]) [logs addObject:url];
    }
    [logs sortUsingComparator:^NSComparisonResult(NSURL *left, NSURL *right) {
        NSDictionary *l = [NSFileManager.defaultManager attributesOfItemAtPath:left.path error:nil];
        NSDictionary *r = [NSFileManager.defaultManager attributesOfItemAtPath:right.path error:nil];
        return [r[NSFileModificationDate] compare:l[NSFileModificationDate]];
    }];
    for (NSURL *url in [logs subarrayWithRange:NSMakeRange(0, MIN(logs.count, 3))])
        [report appendFormat:@"\n===== Previous VM %@ =====\n%@\n", url.URLByDeletingLastPathComponent.lastPathComponent, DiagnosticTail(url)];
    return report;
}

@interface FirmwareLogSender : NSObject
@property(nonatomic, strong) NSTimer *timer;
@property(nonatomic, strong) NSURLSessionDataTask *task;
@property(nonatomic, copy) NSString *address;
+ (instancetype)shared;
- (BOOL)connect:(NSString *)address;
- (void)send;
@end
@implementation FirmwareLogSender
+ (instancetype)shared {
    static FirmwareLogSender *sender; static dispatch_once_t once;
    dispatch_once(&once, ^{ sender = [FirmwareLogSender new]; }); return sender;
}
- (BOOL)connect:(NSString *)address {
    NSString *text = [address stringByTrimmingCharactersInSet:NSCharacterSet.whitespaceAndNewlineCharacterSet];
    struct in_addr ipv4; struct in6_addr ipv6;
    if (inet_pton(AF_INET, text.UTF8String, &ipv4) != 1 && inet_pton(AF_INET6, text.UTF8String, &ipv6) != 1) return NO;
    self.address = text;
    [NSUserDefaults.standardUserDefaults setObject:text forKey:@"remoteLogComputerIP"];
    [self.timer invalidate];
    self.timer = [NSTimer timerWithTimeInterval:3 repeats:YES block:^(NSTimer *timer) { [self send]; }];
    [NSRunLoop.mainRunLoop addTimer:self.timer forMode:NSRunLoopCommonModes];
    [self send]; return YES;
}
- (void)send {
    if (self.task || !self.address.length) return;
    NSString *host = [self.address containsString:@":"] ? [NSString stringWithFormat:@"[%@]", self.address] : self.address;
    NSMutableURLRequest *request = [NSMutableURLRequest requestWithURL:[NSURL URLWithString:[NSString stringWithFormat:@"http://%@:27891/logs", host]]];
    request.HTTPMethod = @"POST"; request.timeoutInterval = 4;
    [request setValue:@"text/plain; charset=utf-8" forHTTPHeaderField:@"Content-Type"];
    request.HTTPBody = [FirmwareDiagnosticReport() dataUsingEncoding:NSUTF8StringEncoding];
    self.task = [NSURLSession.sharedSession dataTaskWithRequest:request completionHandler:^(NSData *data, NSURLResponse *response, NSError *error) {
        dispatch_async(dispatch_get_main_queue(), ^{ self.task = nil; });
    }];
    [self.task resume];
}
@end
