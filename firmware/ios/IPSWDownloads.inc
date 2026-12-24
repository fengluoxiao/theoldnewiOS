// GPL-2.0-or-later. Observes app-owned downloads; leaving this page is harmless.
#import "IPSWTasks.inc"
#import "IPSWPrepareInspect.inc"
#import "IPSWGeneration.inc"

static NSString *IPSWRecordedComponentError(NSDictionary *record) {
    id message = record[@"componentDownloadError"];
    return [message isKindOfClass:NSString.class] && [message length] ? message : nil;
}

static BOOL IPSWCanViewPreparation(NSDictionary *record) {
    return IPSWIsComponentRecord(record) || [NSFileManager.defaultManager fileExistsAtPath:
        [record[@"folder"] URLByAppendingPathComponent:@"extracted"].path];
}

static BOOL IPSWComponentTaskMatches(NSDictionary *record, IPSWTaskManager *manager) {
    return [manager.folder.path isEqual:[record[@"folder"] path]];
}

@interface IPSWPreparationController : UITableViewController
@property(nonatomic) NSDictionary *summary;
@property(nonatomic) NSDictionary *record;
@property(nonatomic) NSDictionary *componentReceipt;
- (instancetype)initWithRecord:(NSDictionary *)record;
@end
@implementation IPSWPreparationController
- (instancetype)initWithRecord:(NSDictionary *)record {
    if ((self = [super initWithStyle:UITableViewStyleInsetGrouped])) {
        [self loadRecord:record];
    }
    return self;
}
- (void)loadRecord:(NSDictionary *)record {
    self.record = record;
    self.componentReceipt = IPSWIsComponentRecord(record) ? IPSWReadStagedComponents(record) : nil;
    NSError *error = nil;
    self.summary = IPSWPreparationSummary(record, &error);
    if (!self.summary) self.summary = @{ @"error":error.localizedDescription ?: @"无法读取 IPSW 恢复清单" };
}
- (void)viewDidLoad {
    [super viewDidLoad];
    self.title = @"设备准备";
    self.tableView.rowHeight = UITableViewAutomaticDimension;
    self.tableView.estimatedRowHeight = 64.0;
    [NSNotificationCenter.defaultCenter addObserver:self selector:@selector(generationChanged:) name:IPSWChanged object:nil];
}
- (void)generationChanged:(NSNotification *)notification {
    IPSWTaskManager *manager = IPSWTaskManager.shared;
    if (notification.object == manager && IPSWComponentTaskMatches(self.record, manager)) {
        NSMutableDictionary *snapshot = manager.record.mutableCopy;
        snapshot[@"folder"] = manager.folder;
        if (![snapshot isEqual:self.record]) [self loadRecord:snapshot];
    }
    [self.tableView reloadData];
}
- (BOOL)canContinueComponents {
    IPSWTaskManager *manager = IPSWTaskManager.shared;
    if (!IPSWIsComponentRecord(self.record) || manager.busy || IPSWGenerationManager.shared.busy ||
        IPSWComponentReceiptRevision(self.record, self.componentReceipt) >= IPSWRangeStagingRevision) return NO;
    id url = self.record[@"url"];
    return [url isKindOfClass:NSString.class] && IPSWRangeAppleURL([NSURL URLWithString:url]);
}
- (NSArray<NSString *> *)componentStatus {
    IPSWTaskManager *manager = IPSWTaskManager.shared;
    if (manager.busy && IPSWComponentTaskMatches(self.record, manager)) {
        return @[@"正在下载并校验组件", manager.message ?: @"正在读取苹果恢复清单…"];
    }
    NSDictionary *receipt = self.componentReceipt;
    NSUInteger revision = IPSWComponentReceiptRevision(self.record, receipt);
    NSString *failure = IPSWRecordedComponentError(self.record);
    if (failure) return @[receipt ? @"组件补齐失败；已暂存数据保留" : @"组件下载失败",
        receipt ? [failure stringByAppendingString:@" 已校验的旧组件仍保存在手机，可再次尝试补齐。"] : failure];
    if ([self.record[@"state"] isEqual:@"paused"])
        return @[@"组件下载已暂停", @"已有进度保存在手机。系统允许后台处理或返回应用时可续传。"];
    if ([self.record[@"componentDownloadCanceled"] isEqual:@YES])
        return @[@"组件下载已取消", @"已有下载进度保留在手机，之后可以续传。"];
    if (revision) {
        NSUInteger count = [receipt[@"components"] count];
        NSMutableString *detail = [NSMutableString stringWithFormat:@"已将 %lu 项 Apple 原始组件保存到手机，并完成下载校验。", (unsigned long)count];
        if ([receipt[@"requiresAEAKeyService"] isEqual:@YES]) [detail appendString:@" 部分系统镜像仍为加密状态。"];
        if ([receipt[@"personalizationRequiredComponents"] count]) [detail appendString:@" 该机型的部分组件仍需要 Apple 启动授权。"];
        if (revision < IPSWRangeStagingRevision) [detail appendString:@" 这是旧版下载记录，可以接着补齐官方组件。"];
        return @[revision < IPSWRangeStagingRevision ? @"已有组件保存在手机" : @"官方组件已下载并暂存", detail];
    }
    if ([self.record[@"state"] isEqual:@"components-downloaded"] || self.record[@"componentStagingRevision"])
        return @[@"下载记录或缓存不完整", @"未找到与该固件匹配的完整下载记录。可在应用中重新校验并续传已有数据。"];
    return @[@"组件尚未下载完整", @"应用会在下载时核对苹果恢复清单并校验取得的组件。"];
}
- (NSInteger)numberOfSectionsInTableView:(UITableView *)tableView { return 3; }
- (NSInteger)tableView:(UITableView *)tableView numberOfRowsInSection:(NSInteger)section { return section == 0 ? 8 : 1; }
- (NSString *)tableView:(UITableView *)tableView titleForHeaderInSection:(NSInteger)section {
    if (section == 2 && IPSWIsComponentRecord(self.record) && ![self canContinueComponents]) return @"启动状态";
    return @[@"IPSW 清单检查", @"准备状态", @"下一步"][section];
}
- (NSString *)tableView:(UITableView *)tableView titleForFooterInSection:(NSInteger)section {
    if (section == 1 && IPSWIsComponentRecord(self.record))
        return @"这些是 Apple 原始恢复组件，不是可启动系统镜像。应用尚未接通自动镜像生成及 Apple 启动授权验证；你不需要手工整理或导入其他文件。";
    if (section == 2 && IPSWIsComponentRecord(self.record))
        return @"下载或补齐官方组件不会自动完成 Apple 系统启动授权。客体进入 SpringBoard 前仍需真实启动验证。";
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
        if (IPSWIsComponentRecord(self.record)) {
            NSArray<NSString *> *status = [self componentStatus];
            titleText = status[0]; detailText = status[1];
        } else {
            IPSWGenerationManager *manager = IPSWGenerationManager.shared;
            titleText = self.summary[@"error"] ? @"无法读取清单" : manager.busy ? @"正在准备旧版设备" : @"手机端设备准备";
            detailText = self.summary[@"error"] ?: (manager.message ?: @"点击下方生成设备，完成后返回主页启动。");
        }
        cell.accessoryType = UITableViewCellAccessoryNone;
    } else {
        BOOL modern = IPSWIsComponentRecord(self.record);
        BOOL canContinue = [self canContinueComponents];
        if (modern) {
            titleText = canContinue ? (self.componentReceipt ? @"继续补齐官方组件" : @"继续下载官方组件") : @"此系统暂不能启动";
            detailText = canContinue ? @"从苹果服务器检查并续传，优先使用手机上的下载缓存。" :
                @"自动启动镜像生成及 Apple 启动授权验证尚未接通。无需手工准备文件。";
        } else {
            titleText = IPSWGenerationManager.shared.busy ? @"取消生成" : @"在手机上生成设备";
            detailText = @"解密、初始化并写入本机固件库";
        }
        cell.accessoryType = !modern || canContinue ? UITableViewCellAccessoryDisclosureIndicator : UITableViewCellAccessoryNone;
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
        BOOL modern = IPSWIsComponentRecord(self.record);
        UIImageView *icon = [[UIImageView alloc] initWithImage:[UIImage systemImageNamed:
            modern ? ([self canContinueComponents] ? @"arrow.down.circle" : @"exclamationmark.circle") : @"gearshape.2"]];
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
    cell.selectionStyle = indexPath.section == 2 && (!IPSWIsComponentRecord(self.record) || [self canContinueComponents])
        ? UITableViewCellSelectionStyleDefault : UITableViewCellSelectionStyleNone;
    return cell;
}
- (void)tableView:(UITableView *)tableView didSelectRowAtIndexPath:(NSIndexPath *)indexPath {
    [tableView deselectRowAtIndexPath:indexPath animated:YES];
    if (indexPath.section == 2) {
        if (IPSWIsComponentRecord(self.record)) {
            if ([self canContinueComponents]) [IPSWTaskManager.shared beginComponentDownload:self.record];
            return;
        }
        if(IPSWGenerationManager.shared.busy) atomic_store(&PreparationCanceled,true);
        else [IPSWGenerationManager.shared generate:self.record];
    }
}
@end

@interface IPSWDownloadsController : UITableViewController <UIDocumentPickerDelegate>
@property(nonatomic) NSArray<NSDictionary *> *catalog;
@property(nonatomic) NSArray<NSDictionary *> *records;
@property(nonatomic) UILabel *progressLabel;
@property(nonatomic) UIProgressView *progressBar;
@property(nonatomic) UIButton *prepareButton;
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
    BOOL hasPreparation = NO;
    for (NSDictionary *record in self.records)
        if (IPSWCanViewPreparation(record)) { hasPreparation = YES; break; }
    self.prepareButton.hidden = !hasPreparation;
}
- (void)cancelWork {
    if(IPSWGenerationManager.shared.busy)atomic_store(&PreparationCanceled,true);else [IPSWTaskManager.shared cancel];
}
- (void)continuePreparation {
    NSMutableArray *ready = [NSMutableArray array];
    for (NSDictionary *record in self.records)
        if (IPSWCanViewPreparation(record)) [ready addObject:record];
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
            NSDictionary *receipt = IPSWReadStagedComponents(item);
            if (IPSWIsComponentRecord(item)) {
                NSString *failure = IPSWRecordedComponentError(item);
                IPSWTaskManager *manager = IPSWTaskManager.shared;
                if (manager.busy && IPSWComponentTaskMatches(item, manager)) cell.detailTextLabel.text = manager.message;
                else if (failure) cell.detailTextLabel.text = [NSString stringWithFormat:@"组件补齐失败：%@ · 点按查看并重试", failure];
                else if ([item[@"componentDownloadCanceled"] isEqual:@YES]) cell.detailTextLabel.text = @"组件下载已取消 · 进度已保留，点按可续传";
                else if (receipt) cell.detailTextLabel.text = [NSString stringWithFormat:@"%lu 项官方组件已校验并暂存 · 系统启动尚未验证", (unsigned long)[receipt[@"components"] count]];
                else if ([state isEqual:@"paused"]) cell.detailTextLabel.text = @"组件下载暂停 · 进度保留，点按可查看并续传";
                else if ([state isEqual:@"incomplete"] || [state isEqual:@"range-fetching"]) cell.detailTextLabel.text = @"组件下载未完成 · 进度保留，点按可查看并重试";
                else cell.detailTextLabel.text = @"等待下载官方组件 · 点按查看设备准备状态";
            }
            else cell.detailTextLabel.text = extracted ? @"已解压 · 点击查看设备准备" : downloaded ? @"IPSW 已保留 · 点击校验并解压" : @"下载未完成 · 点击继续";
            cell.imageView.image = [UIImage systemImageNamed:IPSWIsComponentRecord(item) ? @"externaldrive.badge.checkmark" : extracted ? @"archivebox" : @"arrow.down.doc"];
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
        if (IPSWIsComponentRecord(item) || [NSFileManager.defaultManager fileExistsAtPath:[folder URLByAppendingPathComponent:@"extracted"].path])
            [self showPreparation:item];
        else if ([NSFileManager.defaultManager fileExistsAtPath:[folder URLByAppendingPathComponent:@"firmware.ipsw"].path]) [manager extractRecord:item];
        else [manager beginDownload:item];
    }
}
- (void)documentPicker:(UIDocumentPickerViewController *)controller didPickDocumentsAtURLs:(NSArray<NSURL *> *)urls {
    if (urls.firstObject) [IPSWTaskManager.shared importURL:urls.firstObject];
}
@end
