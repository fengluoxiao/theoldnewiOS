// GPL-2.0-or-later. Apple downloads are resources, never an implicit boot recipe.
#import "IPSWArchive.inc"

static NSURL *IPSWLibrary(void) {
    NSURL *root = [DiagnosticDocuments() URLByAppendingPathComponent:@"FirmwareDownloads" isDirectory:YES];
    [NSFileManager.defaultManager createDirectoryAtURL:root withIntermediateDirectories:YES attributes:nil error:nil];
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
        NSData *data = [NSData dataWithContentsOfURL:[folder URLByAppendingPathComponent:@"source.json"]];
        id record = data ? [NSJSONSerialization JSONObjectWithData:data options:0 error:nil] : nil;
        if ([record isKindOfClass:NSDictionary.class]) {
            NSMutableDictionary *item = [record mutableCopy]; item[@"folder"] = folder; [items addObject:item];
        }
    }
    return items;
}
static void SaveIPSWRecord(NSURL *folder, NSDictionary *record) {
    [[NSJSONSerialization dataWithJSONObject:record options:NSJSONWritingPrettyPrinted error:nil]
        writeToURL:[folder URLByAppendingPathComponent:@"source.json"] atomically:YES];
}

@interface IPSWDownloadsController : UITableViewController <NSURLSessionDownloadDelegate, UIDocumentPickerDelegate>
@property(nonatomic) NSArray<NSDictionary *> *catalog;
@property(nonatomic) NSArray<NSDictionary *> *records;
@property(nonatomic) NSURLSession *session;
@property(nonatomic) NSURLSessionDownloadTask *task;
@property(nonatomic) NSMutableDictionary *record;
@property(nonatomic) NSURL *folder;
@property(nonatomic) UILabel *progressLabel;
@property(nonatomic) UIProgressView *progressBar;
@property(nonatomic) BOOL busy;
@property(atomic) BOOL canceled;
@property(nonatomic) NSTimeInterval lastUpdate;
@end

@implementation IPSWDownloadsController
- (instancetype)init { return [super initWithStyle:UITableViewStyleInsetGrouped]; }
- (void)viewDidLoad {
    [super viewDidLoad]; self.title = @"固件下载";
    NSData *data = [NSData dataWithContentsOfURL:[NSBundle.mainBundle URLForResource:@"FirmwareCatalog" withExtension:@"json"]];
    id catalog = data ? [NSJSONSerialization JSONObjectWithData:data options:0 error:nil] : nil;
    self.catalog = [catalog isKindOfClass:NSDictionary.class] ? catalog[@"firmwares"] : @[];
    self.progressLabel = [UILabel new]; self.progressLabel.numberOfLines = 0;
    self.progressLabel.font = [UIFont preferredFontForTextStyle:UIFontTextStyleFootnote];
    self.progressLabel.text = @"IPSW 从苹果 CDN 下载。解压得到系统资源，完成设备准备后才能启动。";
    self.progressBar = [UIProgressView new];
    UIStackView *stack = [[UIStackView alloc] initWithArrangedSubviews:@[self.progressLabel, self.progressBar]];
    stack.axis = UILayoutConstraintAxisVertical; stack.spacing = 12;
    UIView *header = [[UIView alloc] initWithFrame:CGRectMake(0, 0, 320, 112)];
    stack.translatesAutoresizingMaskIntoConstraints = NO; [header addSubview:stack];
    [NSLayoutConstraint activateConstraints:@[[stack.leadingAnchor constraintEqualToAnchor:header.leadingAnchor constant:20],
        [stack.trailingAnchor constraintEqualToAnchor:header.trailingAnchor constant:-20],
        [stack.topAnchor constraintEqualToAnchor:header.topAnchor constant:16],
        [stack.bottomAnchor constraintLessThanOrEqualToAnchor:header.bottomAnchor constant:-8]]];
    self.tableView.tableHeaderView = header;
    [self reloadRecords];
}
- (void)reloadRecords { self.records = IPSWRecords(); [self.tableView reloadData]; }
- (NSInteger)numberOfSectionsInTableView:(UITableView *)tableView { return 3; }
- (NSInteger)tableView:(UITableView *)tableView numberOfRowsInSection:(NSInteger)section {
    return section == 0 ? 2 : section == 1 ? self.catalog.count : self.records.count;
}
- (NSString *)tableView:(UITableView *)tableView titleForHeaderInSection:(NSInteger)section {
    return @[@"添加固件", @"苹果官方下载", @"已下载资源"][section];
}
- (NSString *)tableView:(UITableView *)tableView titleForFooterInSection:(NSInteger)section {
    return section == 1 ? @"此列表覆盖 iPhoneOS 3 至 iOS 9 的下载样本，不代表这些设备均已支持启动。iPod touch 2G 的 iOS 3.x 官方付费下载未列入。" : nil;
}
- (UITableViewCell *)tableView:(UITableView *)tableView cellForRowAtIndexPath:(NSIndexPath *)indexPath {
    UITableViewCell *cell = [[UITableViewCell alloc] initWithStyle:UITableViewCellStyleSubtitle reuseIdentifier:nil];
    cell.detailTextLabel.numberOfLines = 2;
    cell.accessoryType = UITableViewCellAccessoryDisclosureIndicator;
    if (indexPath.section == 0) {
        cell.textLabel.text = indexPath.row ? @"导入本地 IPSW" : @"粘贴苹果下载地址";
        cell.imageView.image = [UIImage systemImageNamed:indexPath.row ? @"folder" : @"link"];
    } else {
        NSDictionary *item = (indexPath.section == 1 ? self.catalog : self.records)[indexPath.row];
        cell.textLabel.text = [NSString stringWithFormat:@"%@ · iOS %@", item[@"name"] ?: @"IPSW", item[@"version"] ?: @"未知"];
        if (indexPath.section == 1) {
            cell.detailTextLabel.text = [NSString stringWithFormat:@"%@ · %@", item[@"build"],
                [NSByteCountFormatter stringFromByteCount:[item[@"size"] longLongValue] countStyle:NSByteCountFormatterCountStyleFile]];
            cell.imageView.image = [UIImage systemImageNamed:@"arrow.down.circle"];
        } else {
            NSURL *folder = item[@"folder"];
            BOOL extracted = [NSFileManager.defaultManager fileExistsAtPath:[folder URLByAppendingPathComponent:@"extracted"].path];
            BOOL downloaded = [NSFileManager.defaultManager fileExistsAtPath:[folder URLByAppendingPathComponent:@"firmware.ipsw"].path];
            cell.detailTextLabel.text = extracted ? @"已解压 · 待设备准备" : downloaded ? @"已下载 · 点击解压" : @"下载未完成 · 点击重试";
            cell.imageView.image = [UIImage systemImageNamed:extracted ? @"archivebox" : @"arrow.down.doc"];
        }
    }
    return cell;
}
- (void)tableView:(UITableView *)tableView didSelectRowAtIndexPath:(NSIndexPath *)indexPath {
    [tableView deselectRowAtIndexPath:indexPath animated:YES];
    if (self.busy) return;
    if (indexPath.section == 0) {
        if (indexPath.row) {
            UIDocumentPickerViewController *picker = [[UIDocumentPickerViewController alloc] initForOpeningContentTypes:
                @[[UTType typeWithFilenameExtension:@"ipsw"] ?: UTTypeZIP] asCopy:NO];
            picker.delegate = self; [self presentViewController:picker animated:YES completion:nil];
        } else {
            UIAlertController *alert = [UIAlertController alertControllerWithTitle:@"苹果 IPSW 地址" message:@"粘贴苹果 CDN 的 HTTPS 链接"
                preferredStyle:UIAlertControllerStyleAlert];
            [alert addTextFieldWithConfigurationHandler:^(UITextField *field) { field.placeholder = @"https://secure-appldnld.apple.com/…ipsw";
                field.keyboardType = UIKeyboardTypeURL; field.autocapitalizationType = UITextAutocapitalizationTypeNone; }];
            [alert addAction:[UIAlertAction actionWithTitle:@"取消" style:UIAlertActionStyleCancel handler:nil]];
            [alert addAction:[UIAlertAction actionWithTitle:@"下载" style:UIAlertActionStyleDefault handler:^(UIAlertAction *action) {
                NSString *url = [alert.textFields.firstObject.text stringByTrimmingCharactersInSet:NSCharacterSet.whitespaceAndNewlineCharacterSet];
                [self beginDownload:@{@"url":url ?: @"", @"name":@"自定义 IPSW"}];
            }]];
            [self presentViewController:alert animated:YES completion:nil];
        }
    } else if (indexPath.section == 1) [self beginDownload:self.catalog[indexPath.row]];
    else {
        NSDictionary *item = self.records[indexPath.row]; NSURL *folder = item[@"folder"];
        if ([NSFileManager.defaultManager fileExistsAtPath:[folder URLByAppendingPathComponent:@"extracted"].path]) {
            self.progressLabel.text = [NSString stringWithFormat:@"资源已解压，尚待设备准备。\nDocuments/FirmwareDownloads/%@/extracted", folder.lastPathComponent];
        } else if ([NSFileManager.defaultManager fileExistsAtPath:[folder URLByAppendingPathComponent:@"firmware.ipsw"].path]) {
            self.record = [item mutableCopy]; [self.record removeObjectForKey:@"folder"]; self.folder = folder;
            self.canceled = NO; [self setWorking:YES]; [self processArchive];
        } else [self beginDownload:item];
    }
}
- (void)setWorking:(BOOL)busy {
    self.busy = busy;
    self.navigationItem.rightBarButtonItem = busy ? [[UIBarButtonItem alloc] initWithTitle:@"取消"
        style:UIBarButtonItemStylePlain target:self action:@selector(cancelWork)] : nil;
}
- (void)cancelWork { self.canceled = YES; [self.task cancel]; }
- (void)finish:(NSError *)error {
    [self setWorking:NO]; self.task = nil; [self.session finishTasksAndInvalidate]; self.session = nil;
    self.progressLabel.text = error ? error.localizedDescription : @"解压完成。资源已保存在 Documents/FirmwareDownloads，尚待设备准备。";
    if (!error) self.progressBar.progress = 1;
    [self reloadRecords]; [NSNotificationCenter.defaultCenter postNotificationName:@"FirmwareSourcesChanged" object:nil];
}
- (void)beginDownload:(NSDictionary *)metadata {
    NSURL *url = [NSURL URLWithString:metadata[@"url"] ?: @""];
    if (!AppleIPSWURL(url) || ![url.path.pathExtension.lowercaseString isEqual:@"ipsw"]) {
        self.progressLabel.text = @"请输入苹果 CDN 的 HTTPS IPSW 链接"; return;
    }
    self.record = [metadata mutableCopy]; [self.record removeObjectForKey:@"folder"];
    self.record[@"state"] = @"downloading";
    self.folder = [IPSWLibrary() URLByAppendingPathComponent:NSUUID.UUID.UUIDString isDirectory:YES];
    NSError *error = nil;
    if (![NSFileManager.defaultManager createDirectoryAtURL:self.folder withIntermediateDirectories:NO attributes:nil error:&error]) { [self finish:error]; return; }
    SaveIPSWRecord(self.folder, self.record); self.canceled = NO; [self setWorking:YES];
    self.progressLabel.text = @"正在从苹果服务器下载…"; self.progressBar.progress = 0;
    NSURLSessionConfiguration *config = NSURLSessionConfiguration.defaultSessionConfiguration;
    config.timeoutIntervalForRequest = 60; config.timeoutIntervalForResource = 3600;
    self.session = [NSURLSession sessionWithConfiguration:config delegate:self delegateQueue:NSOperationQueue.mainQueue];
    self.task = [self.session downloadTaskWithURL:url]; [self.task resume];
}
- (void)URLSession:(NSURLSession *)session task:(NSURLSessionTask *)task willPerformHTTPRedirection:(NSHTTPURLResponse *)response
        newRequest:(NSURLRequest *)request completionHandler:(void (^)(NSURLRequest *))completionHandler {
    completionHandler(AppleIPSWURL(request.URL) ? request : nil);
}
- (void)URLSession:(NSURLSession *)session downloadTask:(NSURLSessionDownloadTask *)task didWriteData:(int64_t)bytesWritten
        totalBytesWritten:(int64_t)totalBytesWritten totalBytesExpectedToWrite:(int64_t)totalBytesExpectedToWrite {
    if (totalBytesWritten > (INT64_C(8) << 30)) { [self cancelWork]; return; }
    NSTimeInterval now = NSDate.timeIntervalSinceReferenceDate;
    if (now - self.lastUpdate < 0.2) return; self.lastUpdate = now;
    self.progressLabel.text = [NSString stringWithFormat:@"下载中 %@ / %@",
        [NSByteCountFormatter stringFromByteCount:totalBytesWritten countStyle:NSByteCountFormatterCountStyleFile],
        totalBytesExpectedToWrite > 0 ? [NSByteCountFormatter stringFromByteCount:totalBytesExpectedToWrite countStyle:NSByteCountFormatterCountStyleFile] : @"未知大小"];
    self.progressBar.progress = totalBytesExpectedToWrite > 0 ? (double)totalBytesWritten / totalBytesExpectedToWrite : 0;
}
- (void)URLSession:(NSURLSession *)session downloadTask:(NSURLSessionDownloadTask *)task didFinishDownloadingToURL:(NSURL *)location {
    NSHTTPURLResponse *response = (NSHTTPURLResponse *)task.response;
    NSError *error = nil;
    if (![response isKindOfClass:NSHTTPURLResponse.class] || response.statusCode != 200 || !AppleIPSWURL(response.URL)) {
        [self finish:Failure(@"苹果服务器返回了无效的下载响应")]; return;
    }
    if (![NSFileManager.defaultManager moveItemAtURL:location toURL:[self.folder URLByAppendingPathComponent:@"firmware.ipsw"] error:&error]) {
        [self finish:error]; return;
    }
    self.task = nil; [self processArchive];
}
- (void)URLSession:(NSURLSession *)session task:(NSURLSessionTask *)task didCompleteWithError:(NSError *)error {
    if (error && self.busy) [self finish:error];
}
- (void)processArchive {
    self.progressLabel.text = @"正在校验 IPSW…";
    NSURL *folder = self.folder;
    NSMutableDictionary *record = self.record;
    dispatch_async(dispatch_get_global_queue(QOS_CLASS_UTILITY, 0), ^{
        NSURL *archive = [folder URLByAppendingPathComponent:@"firmware.ipsw"];
        NSError *error = nil;
        FILE *file = fopen(archive.fileSystemRepresentation, "rb");
        CC_SHA256_CTX hash; CC_SHA256_Init(&hash);
        uint8_t *buffer = malloc(1024 * 1024); uint64_t bytes = 0;
        if (!file || !buffer) error = Failure(@"无法读取下载的 IPSW");
        while (!error && !self.canceled) {
            size_t length = fread(buffer, 1, 1024 * 1024, file);
            if (!length) { if (ferror(file)) error = Failure(@"读取 IPSW 失败"); break; }
            CC_SHA256_Update(&hash, buffer, (CC_LONG)length); bytes += length;
        }
        if (file) fclose(file); free(buffer);
        unsigned char digest[CC_SHA256_DIGEST_LENGTH]; CC_SHA256_Final(digest, &hash);
        NSMutableString *sha = [NSMutableString stringWithCapacity:64];
        for (unsigned i = 0; i < sizeof(digest); i++) [sha appendFormat:@"%02x", digest[i]];
        if (!error && self.canceled) error = Failure(@"已取消，下载文件已保留");
        if (!error && ((record[@"sha256"] && ![record[@"sha256"] isEqual:sha]) ||
            (record[@"size"] && [record[@"size"] unsignedLongLongValue] != bytes))) error = Failure(@"IPSW 大小或 SHA256 与目录记录不符");
        if (!error) {
            record[@"downloadSHA256"] = sha; record[@"state"] = @"downloaded"; SaveIPSWRecord(folder, record);
            NSURL *staging = [folder URLByAppendingPathComponent:[@".extract-" stringByAppendingString:NSUUID.UUID.UUIDString] isDirectory:YES];
            __block NSTimeInterval last = 0;
            BOOL ok = ExtractIPSW(archive, staging, ^BOOL { return self.canceled; }, ^(uint64_t done, uint64_t total) {
                NSTimeInterval now = NSDate.timeIntervalSinceReferenceDate;
                if (now - last < 0.2) return; last = now;
                dispatch_async(dispatch_get_main_queue(), ^{
                    self.progressLabel.text = [NSString stringWithFormat:@"正在解压 %@ / %@",
                        [NSByteCountFormatter stringFromByteCount:done countStyle:NSByteCountFormatterCountStyleFile],
                        [NSByteCountFormatter stringFromByteCount:total countStyle:NSByteCountFormatterCountStyleFile]];
                    self.progressBar.progress = total ? (double)done / total : 0;
                });
            }, &error);
            if (ok && ![NSFileManager.defaultManager moveItemAtURL:staging toURL:[folder URLByAppendingPathComponent:@"extracted"] error:&error])
                [NSFileManager.defaultManager removeItemAtURL:staging error:nil];
            if (!error) { record[@"state"] = @"extracted"; SaveIPSWRecord(folder, record); }
        }
        dispatch_async(dispatch_get_main_queue(), ^{ [self finish:error]; });
    });
}
- (void)documentPicker:(UIDocumentPickerViewController *)controller didPickDocumentsAtURLs:(NSArray<NSURL *> *)urls {
    if (self.busy || !urls.firstObject) return;
    NSURL *source = urls.firstObject;
    self.folder = [IPSWLibrary() URLByAppendingPathComponent:NSUUID.UUID.UUIDString isDirectory:YES];
    self.record = [@{@"name":source.lastPathComponent, @"state":@"downloaded"} mutableCopy];
    self.canceled = NO; [self setWorking:YES]; self.progressLabel.text = @"正在导入 IPSW…";
    NSURL *folder = self.folder;
    dispatch_async(dispatch_get_global_queue(QOS_CLASS_UTILITY, 0), ^{
        BOOL access = [source startAccessingSecurityScopedResource]; NSError *error = nil;
        NSFileCoordinator *coordinator = [[NSFileCoordinator alloc] initWithFilePresenter:nil];
        __block NSError *copyError = nil;
        [coordinator coordinateReadingItemAtURL:source options:0 error:&error byAccessor:^(NSURL *readable) {
            if ([NSFileManager.defaultManager createDirectoryAtURL:folder withIntermediateDirectories:NO attributes:nil error:&copyError])
                [NSFileManager.defaultManager copyItemAtURL:readable toURL:[folder URLByAppendingPathComponent:@"firmware.ipsw"] error:&copyError];
        }];
        if (access) [source stopAccessingSecurityScopedResource];
        error = error ?: copyError;
        dispatch_async(dispatch_get_main_queue(), ^{
            if (error) [self finish:error]; else { SaveIPSWRecord(folder, self.record); [self processArchive]; }
        });
    });
}
@end
