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

static NSString *IPSWDisplayString(id value) {
    return [value isKindOfClass:NSString.class] && [value length] ? value : nil;
}

static NSString *IPSWRecordDisplayTitle(NSDictionary *record, NSArray<NSDictionary *> *catalog) {
    NSString *name = IPSWDisplayString(record[@"name"]) ?: @"IPSW";
    NSString *device = IPSWDisplayString(record[@"device"]);
    NSString *board = IPSWDisplayString(record[@"board"]);
    NSString *version = IPSWDisplayString(record[@"version"]);
    NSString *build = IPSWDisplayString(record[@"build"]);
    // Older saved imports kept their filename. Prefer the catalog's device
    // label only when the entire persisted identity matches.
    if (device && board && version && build) {
        for (NSDictionary *entry in catalog) {
            if ([device isEqual:entry[@"device"]] && [board isEqual:entry[@"board"]] &&
                [version isEqual:entry[@"version"]] && [build isEqual:entry[@"build"]]) {
                name = IPSWDisplayString(entry[@"name"]) ?: name;
                break;
            }
        }
    }
    NSMutableArray<NSString *> *parts = [NSMutableArray arrayWithObject:name];
    if (version) {
        NSInteger major = version.integerValue;
        NSString *platform = major > 0 && major < 4 ? @"iPhone OS" :
            [device hasPrefix:@"iPad"] && major >= 13 ? @"iPadOS" : @"iOS";
        [parts addObject:[NSString stringWithFormat:@"%@ %@", platform, version]];
    }
    if (build) [parts addObject:build];
    return [parts componentsJoinedByString:@" · "];
}

typedef NS_ENUM(NSUInteger, IPSWComponentAction) {
    IPSWComponentActionNone,
    IPSWComponentActionVerifyCache,
    IPSWComponentActionStageLocal,
    IPSWComponentActionStageRemote,
};

@interface IPSWPreparationController : UITableViewController
@property(nonatomic) NSDictionary *summary;
@property(nonatomic) NSDictionary *record;
@property(nonatomic) NSArray<NSDictionary *> *catalog;
@property(nonatomic) NSDictionary *componentReceipt;
@property(nonatomic) NSProgress *cachedVerificationTask;
@property(nonatomic) BOOL cachedPayloadVerified;
@property(nonatomic) NSString *cachedVerificationMessage;
- (instancetype)initWithRecord:(NSDictionary *)record catalog:(NSArray<NSDictionary *> *)catalog;
@end
@implementation IPSWPreparationController
- (instancetype)initWithRecord:(NSDictionary *)record catalog:(NSArray<NSDictionary *> *)catalog {
    if ((self = [super initWithStyle:UITableViewStyleInsetGrouped])) {
        self.catalog = catalog;
        [self loadRecord:record];
    }
    return self;
}
- (void)cancelCachedVerification {
    if (!self.cachedVerificationTask) return;
    [self.cachedVerificationTask cancel];
    self.cachedVerificationTask = nil;
    self.cachedVerificationMessage = nil;
}
- (void)loadRecord:(NSDictionary *)record {
    [self cancelCachedVerification];
    self.record = record;
    self.componentReceipt = IPSWIsComponentRecord(record) ? IPSWReadStagedComponents(record) : nil;
    self.cachedPayloadVerified = NO;
    self.cachedVerificationMessage = nil;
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
- (void)viewDidDisappear:(BOOL)animated {
    [super viewDidDisappear:animated];
    // This manual, read-only check is scoped to the preparation page. The
    // task manager's background download or extraction continues separately.
    if (self.cachedVerificationTask) {
        [self cancelCachedVerification];
        [self.tableView reloadData];
    }
}
- (void)dealloc {
    [_cachedVerificationTask cancel];
    [NSNotificationCenter.defaultCenter removeObserver:self];
}
- (void)generationChanged:(NSNotification *)notification {
    IPSWTaskManager *manager = IPSWTaskManager.shared;
    if (notification.object == manager && IPSWComponentTaskMatches(self.record, manager)) {
        if (manager.busy) [self cancelCachedVerification];
        NSMutableDictionary *snapshot = manager.record.mutableCopy;
        snapshot[@"folder"] = manager.folder;
        if (![snapshot isEqual:self.record]) [self loadRecord:snapshot];
    }
    [self.tableView reloadData];
}
- (IPSWComponentAction)componentAction {
    if (!IPSWIsComponentRecord(self.record) || self.cachedVerificationTask ||
        IPSWTaskManager.shared.busy || IPSWGenerationManager.shared.busy) return IPSWComponentActionNone;
    NSUInteger revision = IPSWComponentReceiptRevision(self.record, self.componentReceipt);
    if (revision > IPSWRangeStagingRevision) return IPSWComponentActionNone;
    if (revision == IPSWRangeStagingRevision && (!self.cachedVerificationMessage || self.cachedPayloadVerified))
        return IPSWComponentActionVerifyCache;
    if (IPSWHasLocalArchive(self.record)) return IPSWComponentActionStageLocal;
    id url = self.record[@"url"];
    return [url isKindOfClass:NSString.class] && IPSWRangeAppleURL([NSURL URLWithString:url])
        ? IPSWComponentActionStageRemote : IPSWComponentActionNone;
}
- (void)reverifyStagedComponents {
    IPSWComponentAction action = [self componentAction];
    if (action == IPSWComponentActionStageLocal || action == IPSWComponentActionStageRemote) {
        [IPSWTaskManager.shared beginComponentDownload:self.record];
        return;
    }
    if (action != IPSWComponentActionVerifyCache) return;
    NSDictionary *receipt = self.componentReceipt;
    NSDictionary *record = self.record;
    NSURL *folder = record[@"folder"];
    NSProgress *task = [NSProgress discreteProgressWithTotalUnitCount:1];
    self.cachedVerificationTask = task;
    self.cachedPayloadVerified = NO;
    self.cachedVerificationMessage = @"正在重新读取暂存文件正文…";
    [self.tableView reloadData];
    __weak IPSWPreparationController *weakController = self;
    dispatch_async(dispatch_get_global_queue(QOS_CLASS_UTILITY, 0), ^{
        __block CFTimeInterval lastUpdate = 0;
        BOOL verified = IPSWRangeVerifyReceiptPayload(folder, record, receipt, ^BOOL { return task.isCancelled; },
            ^(NSString *component, uint64_t done, uint64_t total) {
                CFTimeInterval now = CACurrentMediaTime();
                if (now - lastUpdate < 0.25 && done < total) return;
                lastUpdate = now;
                NSString *message = [NSString stringWithFormat:@"正在校验 %@：%@ / %@", component,
                    [NSByteCountFormatter stringFromByteCount:(long long)done countStyle:NSByteCountFormatterCountStyleFile],
                    [NSByteCountFormatter stringFromByteCount:(long long)total countStyle:NSByteCountFormatterCountStyleFile]];
                dispatch_async(dispatch_get_main_queue(), ^{
                    IPSWPreparationController *controller = weakController;
                    if (!controller || controller.cachedVerificationTask != task) return;
                    controller.cachedVerificationMessage = message;
                    [controller.tableView reloadData];
                });
            });
        dispatch_async(dispatch_get_main_queue(), ^{
            IPSWPreparationController *controller = weakController;
            if (!controller || controller.cachedVerificationTask != task) return;
            controller.cachedVerificationTask = nil;
            controller.cachedPayloadVerified = verified;
            controller.cachedVerificationMessage = verified
                ? @"本次已重新读取并校验全部暂存组件；Apple 启动授权和可启动性仍未验证。"
                : @"完整复核失败：组件或清单与缓存收据不一致。有原始 IPSW 或有效 Apple 下载地址时，可重新暂存。";
            [controller.tableView reloadData];
        });
    });
}
- (NSArray<NSString *> *)componentStatus {
    IPSWTaskManager *manager = IPSWTaskManager.shared;
    if (self.cachedVerificationTask)
        return @[@"正在完整复核暂存组件", self.cachedVerificationMessage ?: @"正在读取文件正文…"];
    if (manager.busy && IPSWComponentTaskMatches(self.record, manager)) {
        return @[@"正在准备固件组件", manager.message ?: @"正在读取苹果恢复清单…"];
    }
    if (self.cachedVerificationMessage)
        return @[self.cachedPayloadVerified ? @"暂存组件完整复核通过" : @"暂存组件复核失败", self.cachedVerificationMessage];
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
        NSMutableString *detail = [NSMutableString stringWithFormat:@"发现 %lu 项 Apple 原始组件暂存于手机。缓存检查只确认清单和文件大小。", (unsigned long)count];
        if ([receipt[@"requiresAEAKeyService"] isEqual:@YES]) [detail appendString:@" 部分系统镜像仍为加密状态。"];
        if ([receipt[@"personalizationRequiredComponents"] count]) [detail appendString:@" 该机型的部分组件仍需要 Apple 启动授权。"];
        if (revision < IPSWRangeStagingRevision) [detail appendString:@" 这是旧版下载记录，可以接着补齐官方组件。"];
        if (revision > IPSWRangeStagingRevision) return @[@"记录来自更新版本", @"当前版本无法完整复核此记录，已有文件保留。"];
        return @[revision < IPSWRangeStagingRevision ? @"已有组件保存在手机" : @"暂存组件待完整复核", detail];
    }
    if ([self.record[@"state"] isEqual:@"components-downloaded"] || self.record[@"componentStagingRevision"])
        return @[@"下载记录或缓存不完整", @"未找到与该固件匹配的完整下载记录。可在应用中重新校验并续传已有数据。"];
    return @[@"组件尚未下载完整", @"应用会在下载时核对苹果恢复清单并校验取得的组件。"];
}
- (NSInteger)numberOfSectionsInTableView:(UITableView *)tableView { return 3; }
- (NSInteger)tableView:(UITableView *)tableView numberOfRowsInSection:(NSInteger)section { return section == 0 ? 8 : 1; }
- (NSString *)tableView:(UITableView *)tableView titleForHeaderInSection:(NSInteger)section {
    if (section == 0) return IPSWRecordDisplayTitle(self.record, self.catalog);
    if (section == 1) return @"准备状态";
    if (section == 2 && IPSWIsComponentRecord(self.record) && [self componentAction] == IPSWComponentActionNone)
        return @"启动状态";
    return @"下一步";
}
- (NSString *)tableView:(UITableView *)tableView titleForFooterInSection:(NSInteger)section {
    if (section == 1 && IPSWIsComponentRecord(self.record))
        return @"这些是 Apple 原始恢复组件，不是可启动系统镜像。完整复核会重新读取文件，离开此页只会停止手动复核，不会取消下载。Apple 启动授权验证仍未接通。";
    if (section == 2 && IPSWIsComponentRecord(self.record))
        return @"下载或补齐官方组件不会自动完成 Apple 系统启动授权。客体进入 SpringBoard 前仍需真实启动验证。";
    return nil;
}
- (UITableViewCell *)tableView:(UITableView *)tableView cellForRowAtIndexPath:(NSIndexPath *)indexPath {
    UITableViewCell *cell = [[UITableViewCell alloc] initWithStyle:UITableViewCellStyleDefault reuseIdentifier:nil];
    NSString *titleText = nil;
    NSString *detailText = nil;
    BOOL modern = IPSWIsComponentRecord(self.record);
    IPSWComponentAction componentAction = indexPath.section == 2 && modern ? [self componentAction] : IPSWComponentActionNone;
    BOOL rowAction = indexPath.section == 2 && (!modern || componentAction != IPSWComponentActionNone);
    if (indexPath.section == 0) {
        NSArray *keys = @[@"version", @"build", @"product", @"boards", @"target", @"publicKeys", @"nandEpoch", @"components"];
        NSArray *titles = @[@"iOS 版本", @"Build", @"IPSW 产品类型", @"设备板号", @"QEMU 目标配方", @"公开密钥覆盖", @"NAND epoch (SCEP)", @"计划暂存组件（不是启动证明）"];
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
        if (modern) {
            switch (componentAction) {
                case IPSWComponentActionVerifyCache:
                    titleText = @"重新校验暂存组件";
                    detailText = @"重新读取全部组件，与暂存清单、摘要和下载记录逐项比对。";
                    break;
                case IPSWComponentActionStageLocal:
                    titleText = @"从本机 IPSW 重新暂存组件";
                    detailText = @"使用已有的完整 IPSW 校验并补齐缺失或损坏的组件，无需联网。";
                    break;
                case IPSWComponentActionStageRemote:
                    titleText = self.cachedVerificationMessage && !self.cachedPayloadVerified
                        ? @"从 Apple 重新复核并修复组件" : @"继续暂存官方组件";
                    detailText = @"从 Apple CDN 检查并续传，优先复用手机上的有效缓存。";
                    break;
                case IPSWComponentActionNone:
                    titleText = @"此系统暂不能启动";
                    detailText = @"Apple 启动授权验证尚未接通，无需手工准备其他文件。";
                    break;
            }
        } else {
            titleText = IPSWGenerationManager.shared.busy ? @"取消生成" : @"在手机上生成设备";
            detailText = @"解密、初始化并写入本机固件库";
        }
        cell.accessoryType = rowAction ? UITableViewCellAccessoryDisclosureIndicator : UITableViewCellAccessoryNone;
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
        NSString *symbol = !modern ? @"gearshape.2" :
            componentAction == IPSWComponentActionVerifyCache ? @"arrow.triangle.2.circlepath" :
            componentAction == IPSWComponentActionStageLocal ? @"archivebox" :
            componentAction == IPSWComponentActionStageRemote ? @"arrow.down.circle" : @"lock.shield";
        UIImageView *icon = [[UIImageView alloc] initWithImage:[UIImage systemImageNamed:symbol]];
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
    cell.selectionStyle = rowAction ? UITableViewCellSelectionStyleDefault : UITableViewCellSelectionStyleNone;
    return cell;
}
- (void)tableView:(UITableView *)tableView didSelectRowAtIndexPath:(NSIndexPath *)indexPath {
    [tableView deselectRowAtIndexPath:indexPath animated:YES];
    if (indexPath.section == 2) {
        if (IPSWIsComponentRecord(self.record)) {
            [self reverifyStagedComponents];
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
@property(nonatomic) BOOL lastUpdateWasGeneration;
@end
@implementation IPSWDownloadsController
- (instancetype)init { return [super initWithStyle:UITableViewStyleInsetGrouped]; }
- (void)viewDidLoad {
    [super viewDidLoad]; self.title = @"固件下载";
    self.catalog = IPSWLocalFirmwareCatalog();
    self.progressLabel = [UILabel new]; self.progressLabel.numberOfLines = 0;
    self.progressLabel.font = [UIFont preferredFontForTextStyle:UIFontTextStyleFootnote];
    self.progressBar = [UIProgressView new];
    self.prepareButton = [UIButton buttonWithType:UIButtonTypeSystem];
    [self.prepareButton setTitle:@"选择固件查看准备状态" forState:UIControlStateNormal];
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
    if (notification.object == manager) self.lastUpdateWasGeneration = NO;
    else if (notification.object == generation) self.lastUpdateWasGeneration = YES;
    BOOL showGeneration = !manager.busy && (generation.busy ||
        (generation.message.length && (self.lastUpdateWasGeneration || !manager.message.length)));
    NSString *message = showGeneration ? generation.message : manager.message;
    NSDictionary *activeRecord = showGeneration ? (generation.busy ? generation.record : nil) :
        (manager.busy ? manager.record : nil);
    self.progressLabel.text = activeRecord && message.length
        ? [NSString stringWithFormat:@"%@\n%@", IPSWRecordDisplayTitle(activeRecord, self.catalog), message] : message;
    self.progressBar.progress = showGeneration ? generation.fraction : manager.fraction;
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
    if (!ready.count) return;
    UIAlertController *choice = [UIAlertController alertControllerWithTitle:@"选择要继续的固件" message:nil preferredStyle:UIAlertControllerStyleAlert];
    for (NSDictionary *record in ready) {
        NSString *title = IPSWRecordDisplayTitle(record, self.catalog);
        [choice addAction:[UIAlertAction actionWithTitle:title style:UIAlertActionStyleDefault handler:^(UIAlertAction *action) { [self showPreparation:record]; }]];
    }
    [choice addAction:[UIAlertAction actionWithTitle:@"取消" style:UIAlertActionStyleCancel handler:nil]];
    [self presentViewController:choice animated:YES completion:nil];
}
- (void)showPreparation:(NSDictionary *)record {
    IPSWPreparationController *controller = [[IPSWPreparationController alloc] initWithRecord:record catalog:self.catalog];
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
    return section == 0 ? @"返回或切换页面不会停止下载。解压被系统暂停时会保留 IPSW，之后恢复。" :
        section == 1 ? @"目录含 iPhoneOS 3 至 iOS 9 样本以及较新的 iOS/iPadOS 原始组件。下载或解压 IPSW 不代表系统已准备好启动。" : nil;
}
- (UITableViewCell *)tableView:(UITableView *)tableView cellForRowAtIndexPath:(NSIndexPath *)indexPath {
    UITableViewCell *cell = [[UITableViewCell alloc] initWithStyle:UITableViewCellStyleSubtitle reuseIdentifier:nil];
    cell.detailTextLabel.numberOfLines = 2; cell.accessoryType = UITableViewCellAccessoryDisclosureIndicator;
    if (indexPath.section == 0) {
        cell.textLabel.text = indexPath.row ? @"导入本地 IPSW" : @"粘贴苹果下载地址";
        cell.imageView.image = [UIImage systemImageNamed:indexPath.row ? @"folder" : @"link"];
    } else {
        NSDictionary *item = (indexPath.section == 1 ? self.catalog : self.records)[indexPath.row];
        cell.textLabel.text = IPSWRecordDisplayTitle(item, self.catalog);
        cell.textLabel.numberOfLines = 0;
        if (indexPath.section == 1) {
            NSString *size = [item[@"size"] respondsToSelector:@selector(longLongValue)]
                ? [NSByteCountFormatter stringFromByteCount:[item[@"size"] longLongValue] countStyle:NSByteCountFormatterCountStyleFile]
                : @"Apple CDN · 大小以服务器响应为准";
            NSArray *components = [item[@"components"] isKindOfClass:NSArray.class] ? item[@"components"] : nil;
            NSString *needed = components.count ? [NSString stringWithFormat:@"\n暂存计划：%@", [components componentsJoinedByString:@", " ]] : @"";
            cell.detailTextLabel.text = [size stringByAppendingString:needed];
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
                else if (receipt) cell.detailTextLabel.text = [NSString stringWithFormat:@"发现 %lu 项原始组件暂存 · 完整复核尚未重新运行 · 系统启动尚未验证", (unsigned long)[receipt[@"components"] count]];
                else if ([state isEqual:@"paused"]) cell.detailTextLabel.text = @"组件下载暂停 · 进度保留，点按可查看并续传";
                else if ([state isEqual:@"incomplete"] || [state isEqual:@"range-fetching"]) cell.detailTextLabel.text = @"组件下载未完成 · 进度保留，点按可查看并重试";
                else cell.detailTextLabel.text = @"等待下载官方组件 · 点按查看设备准备状态";
            }
            else cell.detailTextLabel.text = extracted ? @"已解压 · 点击查看设备准备" : downloaded ? @"IPSW 已保留 · 点击校验并解压" : @"下载未完成 · 点击继续";
            cell.imageView.image = [UIImage systemImageNamed:IPSWIsComponentRecord(item) ? @"externaldrive" : extracted ? @"archivebox" : @"arrow.down.doc"];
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
