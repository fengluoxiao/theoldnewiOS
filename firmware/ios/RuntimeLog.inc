// GPL-2.0-or-later. The guest keeps running while this host sheet is open.
@interface FirmwareLogController : UIViewController
@property(nonatomic) UITextView *textView;
@property(nonatomic) NSTimer *refreshTimer;
@property(nonatomic) UIBarButtonItem *exportButton;
@property(nonatomic) unsigned long long lastSize;
@property(nonatomic) BOOL hasRead;
@end

@implementation FirmwareLogController
- (void)viewDidLoad {
    [super viewDidLoad];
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
    self.refreshTimer = [NSTimer scheduledTimerWithTimeInterval:1 target:self
        selector:@selector(readLog) userInfo:nil repeats:YES];
}
- (void)viewWillDisappear:(BOOL)animated {
    [self.refreshTimer invalidate]; self.refreshTimer = nil;
    [super viewWillDisappear:animated];
}
- (void)close { [self dismissViewControllerAnimated:YES completion:nil]; }
- (void)readLog {
    NSURL *url = [DiagnosticDocuments() URLByAppendingPathComponent:@"Firmware-host.log"];
    NSDictionary *attributes = [NSFileManager.defaultManager attributesOfItemAtPath:url.path error:nil];
    unsigned long long size = [attributes fileSize];
    if (self.hasRead && size == self.lastSize) return;
    BOOL follow = !self.hasRead || self.textView.contentOffset.y + self.textView.bounds.size.height >=
                                   self.textView.contentSize.height - 60;
    NSError *error = nil;
    NSFileHandle *file = [NSFileHandle fileHandleForReadingFromURL:url error:&error];
    const NSUInteger limit = 256 * 1024;
    unsigned long long offset = size > limit ? size - limit : 0;
    NSData *data = nil;
    if (file && [file seekToOffset:offset error:&error]) data = [file readDataUpToLength:limit error:&error];
    [file closeAndReturnError:nil];
    if (!data) { self.textView.text = error.localizedDescription ?: @"暂时没有运行日志"; return; }
    // The tail may start inside a UTF-8 sequence. Discard only its partial prefix.
    const uint8_t *bytes = data.bytes;
    NSUInteger skip = 0;
    if (offset) while (skip < data.length && (bytes[skip] & 0xc0) == 0x80) skip++;
    NSData *tail = [data subdataWithRange:NSMakeRange(skip, data.length - skip)];
    NSString *text = [[NSString alloc] initWithData:tail encoding:NSUTF8StringEncoding] ?:
                     [[NSString alloc] initWithData:tail encoding:NSISOLatin1StringEncoding];
    text = [text stringByReplacingOccurrencesOfString:[NSString stringWithFormat:@"%C", (unichar)0] withString:@""];
    self.textView.text = offset ? [@"（仅显示日志末尾，导出包含完整文件）\n\n" stringByAppendingString:text ?: @""] : text;
    self.lastSize = size; self.hasRead = YES;
    if (follow && self.textView.text.length) [self.textView scrollRangeToVisible:NSMakeRange(self.textView.text.length - 1, 1)];
}
- (void)exportLogs {
    self.exportButton.enabled = NO;
    dispatch_async(dispatch_get_global_queue(QOS_CLASS_UTILITY, 0), ^{
        NSURL *directory = [[NSURL fileURLWithPath:NSTemporaryDirectory() isDirectory:YES]
            URLByAppendingPathComponent:[@"FirmwareLogs-" stringByAppendingString:NSUUID.UUID.UUIDString] isDirectory:YES];
        NSError *error = nil;
        [NSFileManager.defaultManager createDirectoryAtURL:directory withIntermediateDirectories:YES attributes:nil error:&error];
        NSMutableArray<NSURL *> *files = [NSMutableArray array];
        for (NSString *name in @[@"Firmware-host.log", @"Firmware-host-previous.log", @"Firmware-launch-in-progress.txt"]) {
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
