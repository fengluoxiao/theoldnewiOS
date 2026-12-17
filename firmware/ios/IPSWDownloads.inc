// GPL-2.0-or-later. Observes app-owned downloads; leaving this page is harmless.
#import "IPSWTasks.inc"
@interface IPSWDownloadsController : UITableViewController <UIDocumentPickerDelegate>
@property(nonatomic) NSArray<NSDictionary *> *catalog;
@property(nonatomic) NSArray<NSDictionary *> *records;
@property(nonatomic) UILabel *progressLabel;
@property(nonatomic) UIProgressView *progressBar;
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
    self.progressBar = [UIProgressView new];
    UIStackView *stack = [[UIStackView alloc] initWithArrangedSubviews:@[self.progressLabel, self.progressBar]];
    stack.axis = UILayoutConstraintAxisVertical; stack.spacing = 12;
    UIView *header = [[UIView alloc] initWithFrame:CGRectMake(0, 0, 320, 140)];
    stack.translatesAutoresizingMaskIntoConstraints = NO; [header addSubview:stack];
    [NSLayoutConstraint activateConstraints:@[[stack.leadingAnchor constraintEqualToAnchor:header.leadingAnchor constant:20],
        [stack.trailingAnchor constraintEqualToAnchor:header.trailingAnchor constant:-20],
        [stack.topAnchor constraintEqualToAnchor:header.topAnchor constant:16],
        [stack.bottomAnchor constraintLessThanOrEqualToAnchor:header.bottomAnchor constant:-8]]];
    self.tableView.tableHeaderView = header;
    [NSNotificationCenter.defaultCenter addObserver:self selector:@selector(taskChanged:) name:IPSWChanged object:nil];
    [self taskChanged:nil];
}
- (void)dealloc { [NSNotificationCenter.defaultCenter removeObserver:self]; }
- (void)viewWillAppear:(BOOL)animated { [super viewWillAppear:animated]; [self taskChanged:nil]; }
- (void)taskChanged:(NSNotification *)notification {
    IPSWTaskManager *manager = IPSWTaskManager.shared;
    self.progressLabel.text = manager.message; self.progressBar.progress = manager.fraction;
    self.navigationItem.rightBarButtonItem = manager.busy && !manager.restoring ? [[UIBarButtonItem alloc] initWithTitle:@"取消"
        style:UIBarButtonItemStylePlain target:self action:@selector(cancelWork)] : nil;
    NSArray *records = IPSWRecords();
    if (![records isEqual:self.records]) { self.records = records; [self.tableView reloadData]; }
}
- (void)cancelWork { [IPSWTaskManager.shared cancel]; }
- (NSInteger)numberOfSectionsInTableView:(UITableView *)tableView { return 3; }
- (NSInteger)tableView:(UITableView *)tableView numberOfRowsInSection:(NSInteger)section {
    return section == 0 ? 2 : section == 1 ? self.catalog.count : self.records.count;
}
- (NSString *)tableView:(UITableView *)tableView titleForHeaderInSection:(NSInteger)section {
    return @[@"添加固件", @"苹果官方下载", @"已下载资源"][section];
}
- (NSString *)tableView:(UITableView *)tableView titleForFooterInSection:(NSInteger)section {
    return section == 0 ? @"返回或切换页面不会停止任务。下载支持后台；解压被系统暂停时保留 IPSW，之后恢复。" :
        section == 1 ? @"下载样本覆盖 iPhoneOS 3 至 iOS 9，不代表这些设备均已支持启动。" : nil;
}
- (UITableViewCell *)tableView:(UITableView *)tableView cellForRowAtIndexPath:(NSIndexPath *)indexPath {
    UITableViewCell *cell = [[UITableViewCell alloc] initWithStyle:UITableViewCellStyleSubtitle reuseIdentifier:nil];
    cell.detailTextLabel.numberOfLines = 2; cell.accessoryType = UITableViewCellAccessoryDisclosureIndicator;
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
            cell.detailTextLabel.text = extracted ? @"已解压 · 待设备准备" : downloaded ? @"IPSW 已保留 · 点击校验并解压" : @"下载未完成 · 点击继续";
            cell.imageView.image = [UIImage systemImageNamed:extracted ? @"archivebox" : @"arrow.down.doc"];
        }
    }
    return cell;
}
- (void)tableView:(UITableView *)tableView didSelectRowAtIndexPath:(NSIndexPath *)indexPath {
    [tableView deselectRowAtIndexPath:indexPath animated:YES];
    IPSWTaskManager *manager = IPSWTaskManager.shared; if (manager.busy) return;
    if (indexPath.section == 0 && indexPath.row) {
        UIDocumentPickerViewController *picker = [[UIDocumentPickerViewController alloc] initForOpeningContentTypes:
            @[[UTType typeWithFilenameExtension:@"ipsw"] ?: UTTypeZIP] asCopy:NO];
        picker.delegate = self; [self presentViewController:picker animated:YES completion:nil];
    } else if (indexPath.section == 0) {
        UIAlertController *alert = [UIAlertController alertControllerWithTitle:@"苹果 IPSW 地址" message:@"粘贴苹果 CDN 的 HTTPS 链接"
            preferredStyle:UIAlertControllerStyleAlert];
        [alert addTextFieldWithConfigurationHandler:^(UITextField *field) {
            field.placeholder = @"https://secure-appldnld.apple.com/…ipsw";
            field.keyboardType = UIKeyboardTypeURL; field.autocapitalizationType = UITextAutocapitalizationTypeNone;
        }];
        [alert addAction:[UIAlertAction actionWithTitle:@"取消" style:UIAlertActionStyleCancel handler:nil]];
        [alert addAction:[UIAlertAction actionWithTitle:@"下载" style:UIAlertActionStyleDefault handler:^(UIAlertAction *action) {
            NSString *url = [alert.textFields.firstObject.text stringByTrimmingCharactersInSet:NSCharacterSet.whitespaceAndNewlineCharacterSet];
            [manager beginDownload:@{@"url":url ?: @"", @"name":@"自定义 IPSW"}];
        }]];
        [self presentViewController:alert animated:YES completion:nil];
    } else if (indexPath.section == 1) [manager beginDownload:self.catalog[indexPath.row]];
    else {
        NSDictionary *item = self.records[indexPath.row]; NSURL *folder = item[@"folder"];
        if ([NSFileManager.defaultManager fileExistsAtPath:[folder URLByAppendingPathComponent:@"extracted"].path])
            self.progressLabel.text = [NSString stringWithFormat:@"资源已解压，待设备准备。\nDocuments/FirmwareDownloads/%@/extracted", folder.lastPathComponent];
        else if ([NSFileManager.defaultManager fileExistsAtPath:[folder URLByAppendingPathComponent:@"firmware.ipsw"].path]) [manager extractRecord:item];
        else [manager beginDownload:item];
    }
}
- (void)documentPicker:(UIDocumentPickerViewController *)controller didPickDocumentsAtURLs:(NSArray<NSURL *> *)urls {
    if (urls.firstObject) [IPSWTaskManager.shared importURL:urls.firstObject];
}
@end
