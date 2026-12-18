// GPL-2.0-or-later. App-owned preparation; UI pages only observe it.
#import "IPSWPreparationArguments.inc"
#import "IPSWPreparationRuntime.inc"
extern int onfw_prepare(const char *, void (*)(const char *, size_t));

static NSArray<NSDictionary *> *PreparationCatalog(void) {
    static NSArray *entries; static dispatch_once_t once;
    dispatch_once(&once, ^{
        NSData *data=[NSData dataWithContentsOfURL:[NSBundle.mainBundle URLForResource:@"PreparationCatalog" withExtension:@"json"]];
        id root=data ? [NSJSONSerialization JSONObjectWithData:data options:0 error:nil] : nil;
        entries=[root isKindOfClass:NSDictionary.class] && [root[@"entries"] isKindOfClass:NSArray.class] ? root[@"entries"] : @[];
    }); return entries;
}
static NSDictionary *PreparationEntry(NSDictionary *record, NSError **error) {
    NSDictionary *summary=IPSWPreparationSummary(record,error); if(!summary) return nil;
    NSString *build=summary[@"build"],*version=summary[@"version"];
    NSArray *boards=[summary[@"boards"] componentsSeparatedByString:@"、"];
    NSMutableArray *matches=[NSMutableArray array];
    for(NSDictionary *entry in PreparationCatalog()) {
        if([entry[@"build"] isEqual:build] && [entry[@"version"] isEqual:version] &&
           [boards containsObject:entry[@"board"]] && (!record[@"board"] || [record[@"board"] isEqual:entry[@"board"]])) [matches addObject:entry];
    }
    if(matches.count!=1) {
        if(error) *error=Failure([NSString stringWithFormat:@"未找到唯一的手机端准备配方（iOS %@ / %@ / %@）；原始 IPSW 已保留。",version,build,summary[@"boards"]]);
        return nil;
    }
    return matches.firstObject;
}

@interface IPSWGenerationManager : NSObject
@property(atomic) BOOL busy;
@property(nonatomic) NSString *message;
@property(nonatomic) double fraction;
@property(nonatomic) NSURL *source;
@property(nonatomic) NSURL *device;
@property(nonatomic) NSMutableDictionary *record;
@property(nonatomic) NSString *failure;
@property(nonatomic) NSUInteger step;
@property(nonatomic) NSUInteger steps;
@property(nonatomic) UIBackgroundTaskIdentifier lease;
+ (instancetype)shared;
- (void)generate:(NSDictionary *)record;
- (void)event:(NSDictionary *)event;
@end
static void IPSWPrepareAfterExtraction(NSDictionary *record) {
    [IPSWGenerationManager.shared generate:record];
}

static void PreparationEvent(const char *bytes,size_t length) {
    @autoreleasepool {
        NSData *data=[NSData dataWithBytes:bytes length:length];
        NSDictionary *event=[NSJSONSerialization JSONObjectWithData:data options:0 error:nil];
        if(![event isKindOfClass:NSDictionary.class]) return;
        fprintf(stderr,"[IPSW-PREPARE] %.*s\n",(int)length,bytes);
        dispatch_async(dispatch_get_main_queue(),^{ [IPSWGenerationManager.shared event:event]; });
    }
}
static NSDictionary *PreparationManifest(NSURL *device, NSDictionary *entry, NSError **error) {
    NSData *data=[NSData dataWithContentsOfURL:[device URLByAppendingPathComponent:@"device.lock.json"] options:0 error:error];
    NSDictionary *lock=data ? [NSJSONSerialization JSONObjectWithData:data options:0 error:error] : nil;
    if(![lock isKindOfClass:NSDictionary.class] || ![lock[@"board"] isEqual:entry[@"board"]] ||
       ![lock[@"build"] isEqual:entry[@"build"]]) { if(error && !*error) *error=Failure(@"生成器未写出匹配的设备校验清单");return nil; }
    NSString *board=entry[@"board"]; NSDictionary *profile=FirmwareBoardProfileForBoardConfig(board);
    NSMutableDictionary *files=[@{@"nand":@"nand",@"nor":@"nor.bin"} mutableCopy];
    NSMutableDictionary *manifest=[@{@"format":@1,@"board":board,@"machine":profile[@"machine"],
        @"name":[NSString stringWithFormat:@"%@ · iOS %@",profile[@"name"],entry[@"version"]],
        @"osVersion":entry[@"version"],@"build":entry[@"build"],@"files":files,
        @"preparation":@{@"origin":@"on-device",@"guestBootVerified":@NO}} mutableCopy];
    NSDictionary *machine=[lock[@"machine"] isKindOfClass:NSDictionary.class] ? lock[@"machine"] : @{};
    NSArray *bootArgs=@[];
    if([lock[@"derived"] isKindOfClass:NSDictionary.class] && [lock[@"derived"][@"boot_args"] isKindOfClass:NSString.class])
        bootArgs=[lock[@"derived"][@"boot_args"] componentsSeparatedByString:@" "];
    if([board isEqual:@"n72ap"]) {
        manifest[@"bootArguments"]=bootArgs;
        if(![bootArgs count]) manifest[@"bootArguments"]=@[@"serial=3",@"debug=0x8",@"amfi_allow_any_signature=1",@"cs_enforcement_disable=1"];
    }
    if([board isEqual:@"n72ap"]) {
        files[@"bootrom"]=@"bootrom.bin";files[@"iboot"]=@"iBoot.bin";files[@"gidBlobs"]=@"gid-blobs.bin";
        if(machine[@"aes-uid"])manifest[@"aesUID"]=machine[@"aes-uid"];
        if(machine[@"ecid"])manifest[@"ecid"]=machine[@"ecid"];
    } else {
        files[@"kboot"]=@"kboot.bin";
        NSMutableDictionary *options=machine.mutableCopy;
        id die=lock[@"identity"][@"die_id"];
        if([die isKindOfClass:NSString.class] && [die length])options[@"die-id"]=die;
        manifest[@"machineOptions"]=options;
    }
    return manifest;
}
@implementation IPSWGenerationManager
+ (instancetype)shared {
    static IPSWGenerationManager *manager;static dispatch_once_t once;
    dispatch_once(&once,^{manager=[IPSWGenerationManager new];manager.lease=UIBackgroundTaskInvalid;
        [NSNotificationCenter.defaultCenter addObserver:manager selector:@selector(background) name:UIApplicationDidEnterBackgroundNotification object:nil];
        [NSNotificationCenter.defaultCenter addObserver:manager selector:@selector(foreground) name:UIApplicationDidBecomeActiveNotification object:nil];
    });return manager;
}
- (void)notify { [NSNotificationCenter.defaultCenter postNotificationName:IPSWChanged object:self]; }
- (void)event:(NSDictionary *)event {
    NSString *kind=event[@"event"];
    if([kind isEqual:@"begin"])self.steps=[event[@"steps"] unsignedIntegerValue];
    if([kind isEqual:@"step"]) {self.step=[event[@"index"] unsignedIntegerValue];self.message=event[@"name"];}
    if([kind isEqual:@"progress"]) {
        double step=fmax(0,fmin(1,[event[@"fraction"] doubleValue]));
        self.fraction=self.steps ? ((double)(self.step ? self.step-1 : 0)+step)/self.steps : 0;
        if([event[@"detail"] isKindOfClass:NSString.class])self.message=event[@"detail"];
    }
    if([kind isEqual:@"error"])self.failure=event[@"message"] ?: @"设备准备失败";
    [self notify];
}
- (void)background {
    if(!self.busy)return;
    // Disk processing may continue during the finite iOS lease. GPU work is
    // disabled immediately by the host lifecycle. Never promise unlimited BG.
    atomic_store(&PreparationSuspended,true);
    if(qemu_ios_ui_ready())qemu_ios_ui_pause();
}
- (void)foreground {
    BOOL was=atomic_exchange(&PreparationSuspended,false);
    if(self.busy && was && PreparationArguments && qemu_ios_ui_ready() && !qemu_ios_ui_guest_shutdown_confirmed()) qemu_ios_ui_resume();
}
- (void)generate:(NSDictionary *)item {
    if(self.busy || IPSWTaskManager.shared.busy)return;
    NSError *error=nil;NSDictionary *entry=PreparationEntry(item,&error);
    if(!entry){self.message=error.localizedDescription;[self notify];return;}
    if(atomic_load(&FirmwareEngineClaimed)) {self.message=@"当前进程已初始化另一台设备，请重开宿主后生成。IPSW 已保留。";[self notify];return;}
    self.source=item[@"folder"];self.record=item.mutableCopy;[self.record removeObjectForKey:@"folder"];
    // This final stable directory is not moved after engine initialization.
    // It is invisible to the library until firmware.json is atomically written.
    self.device=[Library() URLByAppendingPathComponent:NSUUID.UUID.UUIDString isDirectory:YES];
    if(![NSFileManager.defaultManager createDirectoryAtURL:self.device withIntermediateDirectories:NO attributes:nil error:&error]) {self.message=error.localizedDescription;[self notify];return;}
    self.busy=YES;self.failure=nil;self.fraction=0;self.message=@"正在手机内准备设备…";
    self.record[@"preparationState"]=@"generating";self.record[@"generatedDevice"]=self.device.lastPathComponent;
    self.record[@"preparationEntry"]=entry[@"id"];SaveIPSWRecord(self.source,self.record);
    atomic_store(&PreparationCanceled,false);atomic_store(&PreparationSuspended,false);
    UIApplication.sharedApplication.idleTimerDisabled=YES;
    __weak typeof(self) weak=self;
    self.lease=[UIApplication.sharedApplication beginBackgroundTaskWithName:@"IPSW device preparation" expirationHandler:^{
        atomic_store(&PreparationCanceled,true);weak.message=@"系统结束了后台时间，正在保留已生成文件…";[weak notify];
    }];
    [self notify];
    dispatch_async(dispatch_get_global_queue(QOS_CLASS_USER_INITIATED,0),^{
        @autoreleasepool {
            NSError *problem=nil;
            NSURL *bootrom=nil;
            if([entry[@"board"] isEqual:@"n72ap"]) {
                NSURL *cache=[IPSWLibrary() URLByAppendingPathComponent:@"bootrom_240_4"];
                if(![NSFileManager.defaultManager fileExistsAtPath:cache.path]) {
                    NSURL *url=[NSURL URLWithString:@"https://github.com/devos50/qemu-ios/releases/download/n72ap_v1/bootrom_240_4"];
                    NSData *rom=[NSData dataWithContentsOfURL:url options:0 error:&problem];
                    if(rom && ![Digest(rom) isEqual:@"55f4d8ea2791ba51dd89934168f38f0fb21ce8762ff614c1e742407c0d3ca054"])problem=Failure(@"启动 ROM 的 SHA256 不符");
                    if(rom && !problem)[rom writeToURL:cache options:NSDataWritingAtomic error:&problem];
                }
                NSData *rom=problem ? nil : [NSData dataWithContentsOfURL:cache options:0 error:&problem];
                if(rom && ![Digest(rom) isEqual:@"55f4d8ea2791ba51dd89934168f38f0fb21ce8762ff614c1e742407c0d3ca054"])problem=Failure(@"缓存启动 ROM 校验失败");
                // The preparer requires an empty output directory. Copy ROM
                // only after create has finished, and retain the input cache.
                if(!problem)bootrom=cache;
            }
            NSURL *helpers=[NSBundle.mainBundle URLForResource:@"GuestTools" withExtension:nil];
            if(!helpers)problem=Failure(@"安装包缺少固定版本的客体辅助文件");
            NSDictionary *request=@{@"entry":entry,@"ipsw":[self.source URLByAppendingPathComponent:@"firmware.ipsw"].path,
                @"out":self.device.path,@"guest_tools":helpers.path ?: @"",
                @"host_executable":NSBundle.mainBundle.executablePath,
                @"bootrom":bootrom.path ?: NSNull.null,
                @"cache":[IPSWLibrary() URLByAppendingPathComponent:@"decrypt-cache"].path,
                @"seed":[NSString stringWithFormat:@"onfw-%@",self.device.lastPathComponent],
                @"language":@"zh-Hans",@"keyboards":@[@"zh_Hans-Pinyin",@"en_US"]};
            NSData *json=[NSJSONSerialization dataWithJSONObject:request options:0 error:&problem];
            int status=problem ? -1 : onfw_prepare([[NSString alloc] initWithData:json encoding:NSUTF8StringEncoding].UTF8String,PreparationEvent);
            // Drain queued error events before choosing the user-facing reason.
            dispatch_sync(dispatch_get_main_queue(),^{});
            if(status && !problem)problem=Failure(self.failure ?: [NSString stringWithFormat:@"手机端生成失败（%d）；详细原因见运行日志",status]);
            if(!problem && bootrom && ![NSFileManager.defaultManager copyItemAtURL:bootrom toURL:[self.device URLByAppendingPathComponent:@"bootrom.bin"] error:&problem]) {}
            NSDictionary *manifest=problem ? nil : PreparationManifest(self.device,entry,&problem);
            if(manifest) {
                NSData *data=[NSJSONSerialization dataWithJSONObject:manifest options:NSJSONWritingPrettyPrinted error:&problem];
                if(data && [data writeToURL:[self.device URLByAppendingPathComponent:@"firmware.json"] options:NSDataWritingAtomic error:&problem]) {
                    if(!Validate(self.device,&problem)) [NSFileManager.defaultManager removeItemAtURL:[self.device URLByAppendingPathComponent:@"firmware.json"] error:nil];
                }
            }
            dispatch_async(dispatch_get_main_queue(),^{
                self.busy=NO;self.record[@"preparationState"]=problem ? @"incomplete" : @"ready";
                if(problem)self.record[@"preparationError"]=problem.localizedDescription;else [self.record removeObjectForKey:@"preparationError"];
                SaveIPSWRecord(self.source,self.record);
                if(!problem) {PreparationDevice=self.device;self.fraction=1;}
                self.message=problem ? [NSString stringWithFormat:@"%@\n原始 IPSW 和未完成的设备文件已保留。",problem.localizedDescription] : @"设备镜像已生成并校验，可返回主页启动。实际系统启动仍以真机结果为准。";
                if(self.lease!=UIBackgroundTaskInvalid){[UIApplication.sharedApplication endBackgroundTask:self.lease];self.lease=UIBackgroundTaskInvalid;}
                UIApplication.sharedApplication.idleTimerDisabled=NO;
                [self notify];[NSNotificationCenter.defaultCenter postNotificationName:@"FirmwareSourcesChanged" object:nil];
            });
        }
    });
}
@end
