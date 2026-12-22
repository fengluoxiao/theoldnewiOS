// GPL-2.0-or-later. Observes app-owned downloads; leaving this page is harmless.
#import "IPSWTasks.inc"
#import "IPSWPrepareInspect.inc"
#import "IPSWGeneration.inc"
@interface IPSWPreparationController : UITableViewController
@property(nonatomic) NSDictionary *summary;
@property(nonatomic) NSDictionary *record;
@property(nonatomic,copy) void (^onImportPreparedDevice)(void);
- (instancetype)initWithRecord:(NSDictionary *)record;
@end
@implementation IPSWPreparationController
- (instancetype)initWithRecord:(NSDictionary *)record {
    if ((self = [super initWithStyle:UITableViewStyleInsetGrouped])) {
        _record=record;NSError *error = nil; _summary = IPSWPreparationSummary(record, &error);
        if (!_summary) _summary = @{ @"error":error.localizedDescription ?: @"无法读取 IPSW 恢复清单" };
    }
    return self;
}
- (void)viewDidLoad {
    [super viewDidLoad];
    self.title = @"设备准备";
    self.tableView.rowHeight = UITableViewAutomaticDimension;
    self.tableView.estimatedRowHeight = 64.0;
    [NSNotificationCenter.defaultCenter addObserver:self selector:@selector(generationChanged:) name:IPSWChanged object:nil];
}
- (void)generationChanged:(NSNotification *)notification { [self.tableView reloadData]; }
- (NSInteger)numberOfSectionsInTableView:(UITableView *)tableView { return 3; }
- (NSInteger)tableView:(UITableView *)tableView numberOfRowsInSection:(NSInteger)section { return section == 0 ? 8 : 1; }
- (NSString *)tableView:(UITableView *)tableView titleForHeaderInSection:(NSInteger)section { return @[@"IPSW 清单检查", @"准备状态", @"下一步"][section]; }
- (NSString *)tableView:(UITableView *)tableView titleForFooterInSection:(NSInteger)section {
    if (section == 1) return @"旧版 iPhoneOS 3–iOS 7 仍走原机型 preparer；UniXNU iPadOS 17/26/27 仅按 BuildManifest 通过 HTTP Range 取必要成员。目前不解密 AEA、不生成 ESP 或 format-2 系统目录。";
    if (section == 2) return @"下载、CRC 校验和 IPSW 解包状态不会等同于可启动设备。用户取消或系统中断会保留已完成组件分块，供之后续传。";
    return nil;
}
- (UITableViewCell *)tableView:(UITableView *)tableView cellForRowAtIndexPath:(NSIndexPath *)indexPath {
    UITableViewCell *cell = [[UITableViewCell alloc] initWithStyle:UITableViewCellStyleDefault reuseIdentifier:nil];
    NSString *titleText = nil;
    NSString *detailText = nil;
    if (indexPath.section == 0) {
        NSArray *keys = @[@"version", @"build", @"product", @"boards", @"target", @"publicKeys", @"nandEpoch", @"components"];
        NSArray *titles = @[@"iOS 版本", @"Build", @"IPSW 产品类型", @"设备板号", @"QEMU 目标配方", @"公开密钥覆盖", @"NAND epoch (SCEP)", @"UniXNU 所需组件"];
        id value = self.summary[keys[indexPath.row]] ?: self.summary[@"error"] ?: @"未知";
        titleText = titles[indexPath.row];
        detailText = [value isKindOfClass:NSString.class] ? value : [value description];
    } else if (indexPath.section == 1) {
        IPSWGenerationManager *manager=IPSWGenerationManager.shared;
        BOOL modern = IPSWRequiredComponents(self.record).count > 0;
        BOOL componentsReady = [self.record[@"state"] isEqual:@"components-downloaded"];
        NSData *receiptData = modern ? [NSData dataWithContentsOfURL:[[self.record[@"folder"] URLByAppendingPathComponent:@"modern-components.json"] standardizedFileURL]] : nil;
        NSDictionary *receipt = receiptData ? [NSJSONSerialization JSONObjectWithData:receiptData options:0 error:nil] : nil;
        BOOL needsAEA = [receipt[@"requiresAEAKeyService"] boolValue];
        titleText = self.summary[@"error"] ? @"无法读取清单" : manager.busy ? @"正在准备旧版设备" : modern && componentsReady ? @"UniXNU 输入组件已下载" : modern ? @"现代 iOS 系统准备器尚未接通" : @"手机端设备准备";
        detailText = self.summary[@"error"] ?: (modern
            ? (componentsReady
                ? (needsAEA ? @"已按 Apple ZIP CRC 校验所需成员；OS/SystemOS 是 AEA1 加密卷，仍需 Apple WKMS/AEA 解密和 UniXNU payload/ESP/format-2 生成。当前不可启动。" : @"已按 Apple ZIP CRC 校验所需成员；仍需 UniXNU payload/ESP/format-2 生成。当前不可启动。")
                : @"已按 IPSW BuildManifest 选择 Customer Erase 成员；AEA 解密、UniXNU payload/ESP 生成及 format-2 清单尚未实现，因此不会标记为可启动设备。")
            : (manager.message ?: @"点击下方生成设备，完成后返回主页启动。"));
        cell.accessoryType = UITableViewCellAccessoryNone;
    } else {
        BOOL modern = IPSWRequiredComponents(self.record).count > 0;
        titleText = IPSWGenerationManager.shared.busy ? @"取消生成" : modern ? @"format-2 生成器未就绪" : @"在手机上生成设备";
        detailText = IPSWGenerationManager.shared.busy ? @"保留 IPSW 和未完成的设备文件" : modern ? @"当前只验证/下载 IPSW 成员，不生成可启动固件" : @"解密、初始化并写入本机固件库";
        cell.accessoryType = modern ? UITableViewCellAccessoryNone : UITableViewCellAccessoryDisclosureIndicator;
    }
    UILabel *titleLabel = [UILabel new];
    titleLabel.text = titleText;
    titleLabel.font = [UIFont preferredFontForTextStyle:UIFontTextStyleBody];
    titleLabel.numberOfLines = 0;
    UILabel *detailLabel = [UILabel new];
    detailLabel.text = detailText;
    detailLabel.font = [UIFont preferredFontForTextStyle:UIFontTextStyleSubheadline];
    detailLabel.textColor = UIColor.secondaryLabelColor;
    detailLabel.numberOfLines = 0;
    UIStackView *stack = [[UIStackView alloc] initWithArrangedSubviews:@[titleLabel, detailLabel]];
    stack.axis = UILayoutConstraintAxisVertical;
    stack.spacing = 4.0;
    UIView *container = stack;
    if (indexPath.section == 2) {
        UIImageView *icon = [[UIImageView alloc] initWithImage:[UIImage systemImageNamed:@"folder.badge.plus"]];
        icon.contentMode = UIViewContentModeScaleAspectFit;
        [icon setContentHuggingPriority:UILayoutPriorityRequired forAxis:UILayoutConstraintAxisHorizontal];
        [icon setContentCompressionResistancePriority:UILayoutPriorityRequired forAxis:UILayoutConstraintAxisHorizontal];
        UIStackView *row = [[UIStackView alloc] initWithArrangedSubviews:@[icon, stack]];
        row.axis = UILayoutConstraintAxisHorizontal;
        row.alignment = UIStackViewAlignmentCenter;
        row.spacing = 12.0;
        container = row;
    }
    container.translatesAutoresizingMaskIntoConstraints = NO;
    [cell.contentView addSubview:container];
    UILayoutGuide *guide = cell.contentView.layoutMarginsGuide;
    [NSLayoutConstraint activateConstraints:@[
        [container.leadingAnchor constraintEqualToAnchor:guide.leadingAnchor],
        [container.trailingAnchor constraintEqualToAnchor:guide.trailingAnchor],
        [container.topAnchor constraintEqualToAnchor:guide.topAnchor constant:8.0],
        [container.bottomAnchor constraintEqualToAnchor:guide.bottomAnchor constant:-8.0]
    ]];
    cell.selectionStyle = indexPath.section == 2 ? UITableViewCellSelectionStyleDefault : UITableViewCellSelectionStyleNone;
    return cell;
}
- (void)tableView:(UITableView *)tableView didSelectRowAtIndexPath:(NSIndexPath *)indexPath {
    [tableView deselectRowAtIndexPath:indexPath animated:YES];
    if (indexPath.section == 2) {
        if(IPSWGenerationManager.shared.busy)atomic_store(&PreparationCanceled,true);
        else if (IPSWRequiredComponents(self.record).count) {
            UIAlertController *alert = [UIAlertController alertControllerWithTitle:@"现代系统输入尚未准备完成"
                message:@"已下载的 UniXNU IPSW 组件不能直接启动。AEA 解密、匹配 profile 的 DarwinBoot/ESP/ADT/trust policy 和 format-2 镜像生成仍需实现。"
                preferredStyle:UIAlertControllerStyleAlert];
            [alert addAction:[UIAlertAction actionWithTitle:@"知道了" style:UIAlertActionStyleDefault handler:nil]];
            [self presentViewController:alert animated:YES completion:nil];
        } else [IPSWGenerationManager.shared generate:self.record];
    }
}
@end

@interface IPSWDownloadsController : UITableViewController <UIDocumentPickerDelegate>
@property(nonatomic) NSArray<NSDictionary *> *catalog;
@property(nonatomic) NSArray<NSDictionary *> *records;
@property(nonatomic) UILabel *progressLabel;
@property(nonatomic) UIProgressView *progressBar;
@property(nonatomic) UIButton *prepareButton;
@property(nonatomic,copy) void (^onImportPreparedDevice)(void);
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
    self.prepareButton = [UIButton buttonWithType:UIButtonTypeSystem];
    [self.prepareButton setTitle:@"继续：设备准备" forState:UIControlStateNormal];
    [self.prepareButton addTarget:self action:@selector(continuePreparation) forControlEvents:UIControlEventTouchUpInside];
    UIStackView *stack = [[UIStackView alloc] initWithArrangedSubviews:@[self.progressLabel, self.progressBar, self.prepareButton]];
    stack.axis = UILayoutConstraintAxisVertical; stack.spacing = 12;
    UIView *header = [[UIView alloc] initWithFrame:CGRectMake(0, 0, 320, 176)];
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
    IPSWGenerationManager *generation=IPSWGenerationManager.shared;
    self.progressLabel.text = generation.busy || generation.message ? generation.message : manager.message;
    self.progressBar.progress = generation.busy || generation.message ? generation.fraction : manager.fraction;
    self.navigationItem.rightBarButtonItem = manager.busy && !manager.restoring ? [[UIBarButtonItem alloc] initWithTitle:@"取消"
        style:UIBarButtonItemStylePlain target:self action:@selector(cancelWork)] : nil;
    NSArray *records = IPSWRecords();
    if (![records isEqual:self.records]) { self.records = records; [self.tableView reloadData]; }
    BOOL hasExtracted = NO;
    for (NSDictionary *record in self.records)
        if ([NSFileManager.defaultManager fileExistsAtPath:[record[@"folder"] URLByAppendingPathComponent:@"extracted"].path]) { hasExtracted = YES; break; }
    self.prepareButton.hidden = !hasExtracted;
}
- (void)cancelWork {
    if(IPSWGenerationManager.shared.busy)atomic_store(&PreparationCanceled,true);else [IPSWTaskManager.shared cancel];
}
- (void)continuePreparation {
    NSMutableArray *ready = [NSMutableArray array];
    for (NSDictionary *record in self.records)
        if ([NSFileManager.defaultManager fileExistsAtPath:[record[@"folder"] URLByAppendingPathComponent:@"extracted"].path]) [ready addObject:record];
    if (ready.count == 1) { [self showPreparation:ready.firstObject]; return; }
    if (!ready.count) return;
    UIAlertController *choice = [UIAlertController alertControllerWithTitle:@"选择要继续的固件" message:nil preferredStyle:UIAlertControllerStyleAlert];
    for (NSDictionary *record in ready) {
        NSString *title = [NSString stringWithFormat:@"%@ · iOS %@", record[@"name"] ?: @"IPSW", record[@"version"] ?: @"未知"];
        [choice addAction:[UIAlertAction actionWithTitle:title style:UIAlertActionStyleDefault handler:^(UIAlertAction *action) { [self showPreparation:record]; }]];
    }
    [choice addAction:[UIAlertAction actionWithTitle:@"取消" style:UIAlertActionStyleCancel handler:nil]];
    [self presentViewController:choice animated:YES completion:nil];
}
- (void)showPreparation:(NSDictionary *)record {
    IPSWPreparationController *controller = [[IPSWPreparationController alloc] initWithRecord:record];
    __weak typeof(self) weakSelf = self;
    controller.onImportPreparedDevice = ^{ if (weakSelf.onImportPreparedDevice) weakSelf.onImportPreparedDevice(); };
    [self.navigationController pushViewController:controller animated:YES];
}
- (NSInteger)numberOfSectionsInTableView:(UITableView *)tableView { return 3; }
- (NSInteger)tableView:(UITableView *)tableView numberOfRowsInSection:(NSInteger)section {
    return section == 0 ? 2 : section == 1 ? self.catalog.count : self.records.count;
}
- (NSString *)tableView:(UITableView *)tableView titleForHeaderInSection:(NSInteger)section {
    return @[@"添加固件", @"苹果官方下载", @"已下载资源"][section];
}
- (NSString *)tableView:(UITableView *)tableView titleForFooterInSection:(NSInteger)section {
    return section == 0 ? @"返回或切换页面不会停止任务。下载支持后台；解压被系统暂停时保留 IPSW，之后恢复。" :
        section == 1 ? @"旧版样本覆盖 iPhoneOS 3 至 iOS 9；UniXNU 目标另外列出 iPadOS 17/26/27 所需的 KernelCache、DeviceTree、trust cache、OS 和 SystemOS。下载或解压 IPSW 仍不等于系统已准备好启动。" : nil;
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
            NSString *size = [item[@"size"] respondsToSelector:@selector(longLongValue)]
                ? [NSByteCountFormatter stringFromByteCount:[item[@"size"] longLongValue] countStyle:NSByteCountFormatterCountStyleFile]
                : @"Apple CDN · 大小以服务器响应为准";
            NSArray *components = [item[@"components"] isKindOfClass:NSArray.class] ? item[@"components"] : nil;
            NSString *needed = components.count ? [NSString stringWithFormat:@"\nUniXNU组件：%@", [components componentsJoinedByString:@", " ]] : @"";
            cell.detailTextLabel.text = [NSString stringWithFormat:@"%@ · %@%@", item[@"build"], size, needed];
            cell.imageView.image = [UIImage systemImageNamed:@"arrow.down.circle"];
        } else {
            NSURL *folder = item[@"folder"];
            BOOL extracted = [NSFileManager.defaultManager fileExistsAtPath:[folder URLByAppendingPathComponent:@"extracted"].path];
            BOOL downloaded = [NSFileManager.defaultManager fileExistsAtPath:[folder URLByAppendingPathComponent:@"firmware.ipsw"].path];
            NSString *state = item[@"state"];
            if ([state isEqual:@"components-downloaded"]) cell.detailTextLabel.text = @"UniXNU 必需成员已下载并做 ZIP CRC 校验 · 尚不可启动";
            else if (extracted && IPSWRequiredComponents(item).count) cell.detailTextLabel.text = @"IPSW 清单已读取 · 点击查看现代准备状态";
            else cell.detailTextLabel.text = extracted ? @"已解压 · 点击查看设备准备" : downloaded ? @"IPSW 已保留 · 点击校验并解压" : @"下载未完成 · 点击继续";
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
            [self showPreparation:item];
        else if ([NSFileManager.defaultManager fileExistsAtPath:[folder URLByAppendingPathComponent:@"firmware.ipsw"].path]) [manager extractRecord:item];
        else [manager beginDownload:item];
    }
}
- (void)documentPicker:(UIDocumentPickerViewController *)controller didPickDocumentsAtURLs:(NSArray<NSURL *> *)urls {
    if (urls.firstObject) [IPSWTaskManager.shared importURL:urls.firstObject];
}
@end
