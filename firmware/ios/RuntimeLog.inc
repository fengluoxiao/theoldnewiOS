// GPL-2.0-or-later. The guest keeps running while this host sheet is open.
@interface FirmwareLogController : UIViewController
@property(nonatomic) UITextView *textView;
@property(nonatomic) NSTimer *refreshTimer;
@property(nonatomic) UIBarButtonItem *exportButton;
@property(nonatomic) unsigned long long lastHostSize;
@property(nonatomic) unsigned long long lastLinuxSize;
@property(nonatomic) unsigned long long lastPreviousHostSize;
@property(nonatomic) unsigned long long lastPreviousLinuxSize;
@property(nonatomic) BOOL hasRead;
@property(nonatomic) BOOL reading;
@property(nonatomic, strong) dispatch_queue_t readQueue;
@end

static unsigned long long RuntimeLogFileSize(NSURL *url) {
    NSDictionary *attributes = [NSFileManager.defaultManager attributesOfItemAtPath:url.path error:nil];
    return [attributes fileSize];
}

static NSString *RuntimeLogText(NSURL *url, unsigned long long size) {
    const NSUInteger limit = 32 * 1024;
    unsigned long long offset = size > limit ? size - limit : 0;
    NSError *error = nil;
    NSFileHandle *file = [NSFileHandle fileHandleForReadingFromURL:url error:&error];
    NSData *data = nil;
    if (file && [file seekToOffset:offset error:&error]) data = [file readDataUpToLength:limit error:&error];
    [file closeAndReturnError:nil];
    if (!data.length) return @"";
    const uint8_t *bytes = data.bytes;
    NSUInteger skip = 0;
    if (offset) {
        while (skip < data.length && bytes[skip] != '\n') skip++;
        if (skip < data.length) skip++;
        else {
            skip = 0;
            while (skip < data.length && (bytes[skip] & 0xc0) == 0x80) skip++;
        }
    }
    NSData *tail = skip ? [data subdataWithRange:NSMakeRange(skip, data.length - skip)] : data;
    NSString *text = [[NSString alloc] initWithData:tail encoding:NSUTF8StringEncoding] ?:
                     [[NSString alloc] initWithData:tail encoding:NSISOLatin1StringEncoding] ?: @"";
    static NSRegularExpression *escape;
    static dispatch_once_t once;
    dispatch_once(&once, ^{
        escape = [NSRegularExpression regularExpressionWithPattern:
            @"\\x1B(?:\\[[0-?]*[ -/]*[@-~]|\\][^\\x07]*(?:\\x07|\\x1B\\\\)|[@-_])"
            options:0 error:nil];
    });
    if (escape) text = [escape stringByReplacingMatchesInString:text options:0
                                                         range:NSMakeRange(0, text.length)
                                                  withTemplate:@""];
    static NSRegularExpression *controls;
    static dispatch_once_t controlsOnce;
    dispatch_once(&controlsOnce, ^{
        controls = [NSRegularExpression regularExpressionWithPattern:
            @"[\\x00-\\x08\\x0B\\x0C\\x0E-\\x1F\\x7F]" options:0 error:nil];
    });
    return controls ? [controls stringByReplacingMatchesInString:text options:0
        range:NSMakeRange(0, text.length) withTemplate:@""] : text;
}

@implementation FirmwareLogController
- (void)viewDidLoad {
    [super viewDidLoad];
    self.readQueue = dispatch_queue_create("org.oldnewios.runtime-log-reader", DISPATCH_QUEUE_SERIAL);
    self.title = @"运行日志";
    self.view.backgroundColor = UIColor.systemBackgroundColor;
    self.navigationItem.leftBarButtonItem = [[UIBarButtonItem alloc] initWithTitle:@"完成"
        style:UIBarButtonItemStyleDone target:self action:@selector(close)];
    self.exportButton = [[UIBarButtonItem alloc] initWithTitle:@"导出"
        style:UIBarButtonItemStylePlain target:self action:@selector(exportLogs)];
    self.navigationItem.rightBarButtonItem = self.exportButton;
    self.textView = [UITextView new];
    self.textView.editable = NO;
    self.textView.font = [UIFont monospacedSystemFontOfSize:11 weight:UIFontWeightRegular];
    self.textView.textContainerInset = UIEdgeInsetsMake(12, 12, 12, 12);
    self.textView.translatesAutoresizingMaskIntoConstraints = NO;
    [self.view addSubview:self.textView];
    [NSLayoutConstraint activateConstraints:@[
        [self.textView.leadingAnchor constraintEqualToAnchor:self.view.leadingAnchor],
        [self.textView.trailingAnchor constraintEqualToAnchor:self.view.trailingAnchor],
        [self.textView.topAnchor constraintEqualToAnchor:self.view.safeAreaLayoutGuide.topAnchor],
        [self.textView.bottomAnchor constraintEqualToAnchor:self.view.bottomAnchor]]];
}
- (void)viewWillAppear:(BOOL)animated {
    [super viewWillAppear:animated];
    [self readLog];
    self.refreshTimer = [NSTimer scheduledTimerWithTimeInterval:2 target:self
        selector:@selector(refreshLog:) userInfo:nil repeats:YES];
}
- (void)viewWillDisappear:(BOOL)animated {
    [self.refreshTimer invalidate]; self.refreshTimer = nil;
    [super viewWillDisappear:animated];
}
- (void)close { [self dismissViewControllerAnimated:YES completion:nil]; }
- (void)refreshLog:(NSTimer *)timer { (void)timer; [self readLog]; }
- (void)readLog {
    if (self.reading) return;
    self.reading = YES;
    const unsigned long long previousHostSize = self.lastPreviousHostSize;
    const unsigned long long previousLinuxSize = self.lastPreviousLinuxSize;
    const unsigned long long hostSize = self.lastHostSize;
    const unsigned long long linuxSize = self.lastLinuxSize;
    const BOOL hasRead = self.hasRead;
    NSURL *hostURL = [DiagnosticDocuments() URLByAppendingPathComponent:@"Firmware-host.log"];
    NSURL *linuxURL = [DiagnosticDocuments() URLByAppendingPathComponent:@"Firmware-linux-console.log"];
    NSURL *previousHostURL = [DiagnosticDocuments() URLByAppendingPathComponent:@"Firmware-host-previous.log"];
    NSURL *previousLinuxURL = [DiagnosticDocuments() URLByAppendingPathComponent:@"Firmware-linux-console-previous.log"];
    __weak typeof(self) weakSelf = self;
    dispatch_async(self.readQueue, ^{
        unsigned long long nextHostSize = RuntimeLogFileSize(hostURL);
        unsigned long long nextLinuxSize = RuntimeLogFileSize(linuxURL);
        unsigned long long nextPreviousHostSize = RuntimeLogFileSize(previousHostURL);
        unsigned long long nextPreviousLinuxSize = RuntimeLogFileSize(previousLinuxURL);
        const BOOL changed = !hasRead || nextHostSize != hostSize ||
            nextLinuxSize != linuxSize || nextPreviousHostSize != previousHostSize ||
            nextPreviousLinuxSize != previousLinuxSize;
        NSString *hostText = changed ? RuntimeLogText(hostURL, nextHostSize) : nil;
        NSString *linuxText = changed ? RuntimeLogText(linuxURL, nextLinuxSize) : nil;
        NSString *previousHostText = changed ? RuntimeLogText(previousHostURL, nextPreviousHostSize) : nil;
        NSString *previousLinuxText = changed ? RuntimeLogText(previousLinuxURL, nextPreviousLinuxSize) : nil;
        NSMutableString *combined = [NSMutableString string];
        if (changed) {
            if (hostText.length || linuxText.length || previousHostText.length || previousLinuxText.length)
                [combined appendString:@"（仅显示各文件末尾 32 KiB，导出包含完整文件）\n\n"];
            if (previousHostText.length || previousLinuxText.length) {
                [combined appendString:@"\n===== 上一轮宿主 / Kernarium 框架 =====\n"];
                [combined appendString:previousHostText.length ? previousHostText : @"（无上一轮宿主日志）\n"];
                if (![combined hasSuffix:@"\n"]) [combined appendString:@"\n"];
                [combined appendString:@"\n===== 上一轮 Linux 客体控制台 =====\n"];
                [combined appendString:previousLinuxText.length ? previousLinuxText : @"（无上一轮 Linux 客体日志）\n"];
                if (![combined hasSuffix:@"\n"]) [combined appendString:@"\n"];
            }
            [combined appendString:@"\n===== 本轮宿主 / Kernarium 框架 =====\n"];
            [combined appendString:hostText.length ? hostText : @"（尚无本轮宿主日志）\n"];
            if (![combined hasSuffix:@"\n"]) [combined appendString:@"\n"];
            [combined appendString:@"\n===== 本轮 Linux 客体控制台 =====\n"];
            [combined appendString:linuxText.length ? linuxText : @"（尚未收到本轮 Linux 客体输出）\n"];
        }
        dispatch_async(dispatch_get_main_queue(), ^{
            FirmwareLogController *controller = weakSelf;
            if (!controller) return;
            controller.reading = NO;
            if (!changed) return;
            BOOL follow = !hasRead || controller.textView.contentOffset.y + controller.textView.bounds.size.height >= controller.textView.contentSize.height - 60;
            controller.textView.text = combined;
            controller.lastHostSize = nextHostSize;
            controller.lastLinuxSize = nextLinuxSize;
            controller.lastPreviousHostSize = nextPreviousHostSize;
            controller.lastPreviousLinuxSize = nextPreviousLinuxSize;
            controller.hasRead = YES;
            if (follow && controller.textView.text.length)
                [controller.textView scrollRangeToVisible:NSMakeRange(controller.textView.text.length - 1, 1)];
        });
    });
}
- (void)exportLogs {
    self.exportButton.enabled = NO;
    dispatch_async(dispatch_get_global_queue(QOS_CLASS_UTILITY, 0), ^{
        NSURL *directory = [[NSURL fileURLWithPath:NSTemporaryDirectory() isDirectory:YES]
            URLByAppendingPathComponent:[@"FirmwareLogs-" stringByAppendingString:NSUUID.UUID.UUIDString] isDirectory:YES];
        NSError *error = nil;
        [NSFileManager.defaultManager createDirectoryAtURL:directory withIntermediateDirectories:YES attributes:nil error:&error];
        NSMutableArray<NSURL *> *files = [NSMutableArray array];
        for (NSString *name in @[@"Firmware-host.log", @"Firmware-host-previous.log",
                                 @"Firmware-linux-console.log", @"Firmware-linux-console-previous.log",
                                 @"Firmware-launch-in-progress.txt", @"Firmware-last-runtime-stop.txt"]) {
            NSURL *source = [DiagnosticDocuments() URLByAppendingPathComponent:name];
            if (error || ![NSFileManager.defaultManager fileExistsAtPath:source.path]) continue;
            NSURL *copy = [directory URLByAppendingPathComponent:name];
            if ([NSFileManager.defaultManager copyItemAtURL:source toURL:copy error:&error]) [files addObject:copy];
        }
        dispatch_async(dispatch_get_main_queue(), ^{
            self.exportButton.enabled = YES;
            if (error || !files.count || !self.view.window) {
                [NSFileManager.defaultManager removeItemAtURL:directory error:nil];
                if (!self.view.window) return;
                UIAlertController *alert = [UIAlertController alertControllerWithTitle:@"无法导出日志"
                    message:error.localizedDescription ?: @"暂时没有日志文件" preferredStyle:UIAlertControllerStyleAlert];
                [alert addAction:[UIAlertAction actionWithTitle:@"好" style:UIAlertActionStyleDefault handler:nil]];
                [self presentViewController:alert animated:YES completion:nil];
                return;
            }
            UIActivityViewController *share = [[UIActivityViewController alloc] initWithActivityItems:files applicationActivities:nil];
            share.popoverPresentationController.barButtonItem = self.exportButton;
            share.completionWithItemsHandler = ^(UIActivityType type, BOOL completed, NSArray *items, NSError *shareError) {
                [NSFileManager.defaultManager removeItemAtURL:directory error:nil];
            };
            [self presentViewController:share animated:YES completion:nil];
        });
    });
}
@end
