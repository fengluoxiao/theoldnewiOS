// GPL-2.0-or-later. File preparation and guest phase adapter share one process.
extern int onios_preparation_request(int, const char *);
extern int onios_preparation_status(void);
extern int onios_preparation_powerdown(void);
static atomic_bool FirmwareEngineClaimed;
static atomic_bool PreparationCanceled;
static atomic_bool PreparationSuspended;
static atomic_int PreparationEngineExit;
static NSArray<NSString *> *PreparationArguments;
static NSURL *PreparationDevice;
static NSDictionary *PreparationMachine;
static NSArray<NSString *> *PreparationFixedArguments;

const char *onfw_preparation_hardware(void) {
    static NSData *json; static dispatch_once_t once;
    dispatch_once(&once, ^{
        NSMutableArray *list = [NSMutableArray array];
        for (int i = 0; ; i++) {
            const QemuIosDeviceInfo *d = qemu_ios_device_info_at(i);
            if (!d) break;
            [list addObject:@{@"machine":@(d->machine), @"board":@(d->board),
                @"screenWidth":@(d->screen_width), @"screenHeight":@(d->screen_height),
                @"hasCellular":@(d->has_cellular), @"hasUSBHost":@(d->has_usb_host), @"hasCompass":@(d->has_compass)}];
        }
        NSMutableData *terminated = [[NSJSONSerialization dataWithJSONObject:list options:0 error:nil] mutableCopy];
        [terminated appendBytes:"" length:1]; json = terminated;
    }); return json.bytes;
}

// Parse QEMU's doubled-comma escaping; never split an escaped path into a new
// property. Keep every non-boot option invariant after the first qemu_init.
static NSDictionary *PreparationParseMachine(NSString *text) {
    NSMutableArray *parts = [NSMutableArray array]; NSMutableString *part = [NSMutableString string];
    for (NSUInteger i = 0; i < text.length; i++) {
        unichar c = [text characterAtIndex:i];
        if (c == ',' && i+1 < text.length && [text characterAtIndex:i+1] == ',') { [part appendString:@","]; i++; }
        else if (c == ',') { [parts addObject:part.copy]; [part setString:@""]; }
        else [part appendFormat:@"%C",c];
    }
    [parts addObject:part];
    NSMutableDictionary *values = [NSMutableDictionary dictionaryWithObject:parts.firstObject ?: @"" forKey:@"$machine"];
    for (NSString *item in [parts subarrayWithRange:NSMakeRange(1, parts.count-1)]) {
        NSRange equals = [item rangeOfString:@"="];
        if (equals.location == NSNotFound || !equals.location) return nil;
        NSString *key = [item substringToIndex:equals.location];
        if (values[key]) return nil;
        values[key] = [item substringFromIndex:equals.location+1];
    }
    return values;
}
static int PreparationOperation(int command, NSString *kboot) {
    if (!onios_preparation_request(command, kboot.UTF8String)) return -1;
    for (NSUInteger i = 0; i < 1200; i++) {
        int status = onios_preparation_status();
        if (status != 5) return status;
        usleep(50000);
    } return -2;
}
static void *PreparationRunEngine(void *context) {
    @autoreleasepool {
        pthread_set_qos_class_self_np(QOS_CLASS_USER_INITIATED, 0);
        NSArray<NSString *> *args = (__bridge_transfer NSArray *)context;
        char **argv = calloc(args.count+1,sizeof(char *));
        for (NSUInteger i=0;i<args.count;i++) argv[i]=strdup(args[i].UTF8String);
        int status = onios_run((int)args.count,argv);
        atomic_store(&PreparationEngineExit,status ? status : -1);
        for (NSUInteger i=0;i<args.count;i++) free(argv[i]); free(argv);
    } return NULL;
}
int onfw_preparation_start(int argc, const char *const *argv) {
    @autoreleasepool {
        if (argc < 1 || onios_interpreter()!=1 || onios_codec_mask()!=31) return 0;
        NSMutableArray<NSString *> *args=[NSMutableArray array];
        for(int i=0;i<argc;i++) { NSString *s=argv[i] ? @(argv[i]) : nil; if(!s) return 0; [args addObject:s]; }
        NSUInteger index=[args indexOfObject:@"-M"];
        if(index==NSNotFound || index+1>=args.count) return 0;
        NSDictionary *machine=PreparationParseMachine(args[index+1]); if(!machine) return 0;
        if (![args containsObject:@"tcg,thread=single,tb-size=64"] || ![args containsObject:@"-no-shutdown"]) return 0;
        NSMutableArray *fixed=args.mutableCopy; [fixed removeObjectsInRange:NSMakeRange(index,2)];
        if (PreparationArguments) {
            NSMutableDictionary *old=PreparationMachine.mutableCopy,*next=machine.mutableCopy;
            [old removeObjectForKey:@"kboot"]; [next removeObjectForKey:@"kboot"];
            if (![old isEqual:next] || ![PreparationFixedArguments isEqual:fixed]) return 0;
            int state=PreparationOperation(1,nil);
            if(state==1 || state==4) state=PreparationOperation(2,nil);
            if(state!=2 && state!=3) {
                fprintf(stderr,"[IPSW-PREPARE-REUSE] checkpoint-refused state=%d\\n",state);
                return 0;
            }
            int resumed=PreparationOperation(3,machine[@"kboot"]);
            if(resumed!=1) {
                fprintf(stderr,"[IPSW-PREPARE-REUSE] reset-resume-refused state=%d\\n",resumed);
                return 0;
            }
            PreparationMachine=machine; return 1;
        }
        if (atomic_exchange(&FirmwareEngineClaimed,true)) return 0;
        PreparationArguments=args.copy; PreparationMachine=machine; PreparationFixedArguments=fixed.copy;
        pthread_attr_t attr;pthread_attr_init(&attr);pthread_attr_setstacksize(&attr,8*1024*1024);
        pthread_attr_setdetachstate(&attr,PTHREAD_CREATE_DETACHED);
        pthread_t thread;void *context=(__bridge_retained void *)args;
        int result=pthread_create(&thread,&attr,PreparationRunEngine,context);pthread_attr_destroy(&attr);
        if(result) { CFBridgingRelease(context); return 0; }
        // -S/GDB n72 preparation is allowed to start paused. The handoff
        // callback will continue it. Do not implicitly resume it here.
        for(NSUInteger i=0;i<2400;i++) {
            if(qemu_ios_ui_ready()) return 1;
            if(atomic_load(&PreparationEngineExit)) return 0;
            usleep(50000);
        } return 0;
    }
}
int onfw_preparation_poll(void) {
    if(atomic_load(&PreparationEngineExit)) return -10;
    if(!qemu_ios_ui_ready()) return -11;
    return PreparationOperation(1,nil);
}
int onfw_preparation_stop(void) { return PreparationOperation(2,nil); }
int onfw_preparation_powerdown(void) { return qemu_ios_ui_shutdown(); }
bool onfw_preparation_canceled(void) { return atomic_load(&PreparationCanceled); }

// The first Start after generation reuses the sealed machine. Its NAND/NOR
// descriptors still point at this exact instance. Switching devices requires
// a new app process; never clear the engine's initialization guard.
static BOOL PreparationOwnsDevice(NSURL *folder) {
    return PreparationArguments && PreparationDevice && [folder.path isEqual:PreparationDevice.path];
}
static BOOL PreparationLaunch(NSURL *folder, NSDictionary *manifest) {
    if(!PreparationOwnsDevice(folder)) return NO;
    int checkpoint=PreparationOperation(1,nil);
    if(checkpoint==1 || checkpoint==4) checkpoint=PreparationOperation(2,nil);
    if(checkpoint!=2 && checkpoint!=3) return NO;
    NSString *relative=manifest[@"files"][@"kboot"];
    NSString *kboot=relative ? [folder URLByAppendingPathComponent:relative].path : nil;
    return PreparationOperation(3,kboot)==1;
}
