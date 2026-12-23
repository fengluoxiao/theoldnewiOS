// GPL-2.0-or-later. Observes app-owned downloads; leaving this page is harmless.
#import "IPSWTasks.inc"
#import "IPSWPrepareInspect.inc"
#import "IPSWGeneration.inc"
@interface IPSWPreparationController : UITableViewController <UIDocumentPickerDelegate>
@property(nonatomic) NSDictionary *summary;
@property(nonatomic) NSDictionary *record;
@property(nonatomic) BOOL packageBusy;
@property(nonatomic,copy) NSString *packageStatus;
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
    if (section == 1) return @"现代 IPSW 下载只取得 BuildManifest 选中的原始组件。这里可以校验并组装已有的五件套输入目录；不会从 IPSW 自行生成 UEFI、ESP 或 DarwinBoot payload，也不会把组装完成当成系统启动成功。";
    if (section == 2) return @"选择包含 guest-inputs.json 及 firmware、variables、ESP、OS、SystemOS 的已准备目录。AEA 加密卷会被拒绝；通过文件结构校验只证明包可读，不证明 Apple 系统可启动。";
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
        NSData *receiptData = modern ? [NSData dataWithContentsOfURL:[[self.record[@"folder"] URLByAppendingPathComponent:@"modern-components.json"] standardizedURL]] : nil;
        NSDictionary *receipt = receiptData ? [NSJSONSerialization JSONObjectWithData:receiptData options:0 error:nil] : nil;
        BOOL needsAEA = [receipt[@"requiresAEAKeyService"] boolValue];
        if (self.summary[@"error"]) titleText = @"无法读取清单";
        else if (self.packageBusy) titleText = @"正在校验并组装输入目录";
        else if (self.packageStatus.length) titleText = [self.packageStatus hasPrefix:@"输入已验证"] ? @"输入已验证并组装" : @"客体输入组装状态";
        else if (manager.busy) titleText = @"正在准备旧版设备";
        else if (modern && componentsReady) titleText = @"UniXNU IPSW 组件已下载";
        else titleText = modern ? @"现代 IPSW 组件已检查" : @"手机端设备准备";
        detailText = self.summary[@"error"] ?: (self.packageBusy || self.packageStatus.length ? self.packageStatus : modern
            ? (componentsReady
                ? (needsAEA ? @"IPSW 成员已通过 ZIP CRC 校验；OS/SystemOS 仍为 AEA1。准备目录选择器只接受已经合法解密并配好启动组件的输入，不会解密 Apple 卷或生成 DarwinBoot。" : @"IPSW 成员已通过 ZIP CRC 校验；UEFI、variables、ESP 与 DarwinBoot payload 仍需准备。下载完成不可启动。")
                : @"已按 IPSW BuildManifest 选择 Customer Erase 成员；下载与解压不会产生 UEFI、variables、ESP 或 DarwinBoot payload。")
            : (manager.message ?: @"点击下方生成设备，完成后返回主页启动。"));
        cell.accessoryType = UITableViewCellAccessoryNone;
    } else {
        BOOL modern = IPSWRequiredComponents(self.record).count > 0;
        titleText = self.packageBusy ? @"正在组装" : IPSWGenerationManager.shared.busy ? @"取消生成" : modern ? @"导入并组装已准备的五件套" : @"在手机上生成设备";
        detailText = self.packageBusy ? @"正在检查文件格式、版本匹配与可用空间" : modern ? @"选择已经包含 UEFI、variables、ESP、OS、SystemOS 的目录。应用不会把下载到的 IPSW 冒充成已生成的可启动系统。" : @"解密、初始化并写入本机固件库";
        cell.accessoryType = UITableViewCellAccessoryDisclosureIndicator;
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
        if (self.packageBusy) return;
        if (IPSWRequiredComponents(self.record).count) [self choosePreparedInputs];
        else if(IPSWGenerationManager.shared.busy) atomic_store(&PreparationCanceled,true);
        else [IPSWGenerationManager.shared generate:self.record];
    }
}
- (void)choosePreparedInputs {
    UIDocumentPickerViewController *picker = [[UIDocumentPickerViewController alloc]
        initWithDocumentTypes:@[UTTypeFolder.identifier] inMode:UIDocumentPickerModeOpen];
    picker.delegate = self;
    [self presentViewController:picker animated:YES completion:nil];
}
- (void)documentPicker:(UIDocumentPickerViewController *)controller
 didPickDocumentsAtURLs:(NSArray<NSURL *> *)urls {
    NSURL *source = urls.firstObject;
    if (!source || self.packageBusy) return;
    self.packageBusy = YES;
    self.packageStatus = @"正在检查输入清单、镜像和空闲空间…";
    [self.tableView reloadSections:[NSIndexSet indexSetWithIndex:1] withRowAnimation:UITableViewRowAnimationNone];
    __weak typeof(self) weakSelf = self;
    NSDictionary *record = self.record;
    dispatch_async(dispatch_get_global_queue(QOS_CLASS_UTILITY, 0), ^{
        BOOL access = [source startAccessingSecurityScopedResource];
        __block NSError *problem = nil;
        __block NSURL *package = nil;
        NSFileCoordinator *coordinator = [[NSFileCoordinator alloc] initWithFilePresenter:nil];
        [coordinator coordinateReadingItemAtURL:source options:0 error:&problem byAccessor:^(NSURL *readable) {
            package = ONFModernCreateGuestPackage(readable, record, &problem);
        }];
        if (access) [source stopAccessingSecurityScopedResource];
        dispatch_async(dispatch_get_main_queue(), ^{
            IPSWPreparationController *controller = weakSelf;
            if (!controller) return;
            controller.packageBusy = NO;
            controller.packageStatus = package
                ? [NSString stringWithFormat:@"输入已验证并组装到 %@。本次只证明输入文件结构及版本匹配，客体启动尚未验证。", package.lastPathComponent]
                : (problem.localizedDescription ?: @"输入目录无法读取；没有创建客体包。");
            [controller.tableView reloadData];
            if (!package) return;
            UIAlertController *alert = [UIAlertController alertControllerWithTitle:@"客体输入已组装"
                message:@"五件套文件已校验并写入固件库；这不代表 Apple 系统已启动。后续仍需真实客体运行证据。"
                preferredStyle:UIAlertControllerStyleAlert];
            [alert addAction:[UIAlertAction actionWithTitle:@"返回固件库" style:UIAlertActionStyleDefault
                handler:^(__unused UIAlertAction *action) {
                    if (controller.onImportPreparedDevice) controller.onImportPreparedDevice();
                }]];
            [controller presentViewController:alert animated:YES completion:nil];
        });
    });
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
