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
static char PreparationStartFailure[512];

static int PreparationRefuse(NSString *reason) {
    snprintf(PreparationStartFailure, sizeof(PreparationStartFailure), "%s", reason.UTF8String ?: "unspecified preparation error");
    fprintf(stderr, "[IPSW-PREPARE-ADMISSION] refused: %s\n", PreparationStartFailure);
    fflush(stderr);
    return 0;
}

const char *onfw_preparation_start_failure(void) { return PreparationStartFailure; }

// Ignore only phase-local outputs/handshake flags. Keep storage, TCI, device,
// memory and remaining QEMU values invariant across the retained VM phases.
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
        PreparationStartFailure[0]=0;
        if(argc<1) return PreparationRefuse(@"empty interpreter argument list");
        int interpreter=onios_interpreter();
        if(interpreter!=1) return PreparationRefuse([NSString stringWithFormat:@"interpreter unavailable (state=%d)",interpreter]);
        unsigned codecs=onios_codec_mask();
        if(codecs!=31) return PreparationRefuse([NSString stringWithFormat:@"required media codec mask 31; engine reports %u",codecs]);
        NSMutableArray<NSString *> *args=[NSMutableArray array];
        for(int i=0;i<argc;i++) { NSString *s=argv[i] ? @(argv[i]) : nil; if(!s) return PreparationRefuse([NSString stringWithFormat:@"argument %d is not valid UTF-8",i]); [args addObject:s]; }
        NSUInteger index=[args indexOfObject:@"-M"];
        if(index==NSNotFound || index+1>=args.count) return PreparationRefuse(@"missing -M machine argument");
        NSDictionary *machine=PreparationParseMachine(args[index+1]); if(!machine) return PreparationRefuse(@"QEMU -M machine options could not be parsed");
        if (![args containsObject:@"tcg,thread=single,tb-size=64"]) return PreparationRefuse(@"expected the no-JIT TCI interpreter settings");
        if (![args containsObject:@"-no-shutdown"]) return PreparationRefuse(@"missing -no-shutdown; preparation cannot retain this VM");
        NSMutableArray *withoutMachine=args.mutableCopy; [withoutMachine removeObjectsInRange:NSMakeRange(index,2)];
        NSArray *fixed=PreparationNormalizeArguments(withoutMachine);
        if(!fixed) return PreparationRefuse(@"a phase-specific -serial or -gdb option has no value");
        if (PreparationArguments) {
            NSDictionary *old=PreparationMachineIdentity(PreparationMachine),*next=PreparationMachineIdentity(machine);
            if (![old isEqual:next]) return PreparationRefuse(@"machine, storage, or hardware identity changed between preparation phases");
            if (![PreparationFixedArguments isEqual:fixed]) return PreparationRefuse(@"fixed QEMU options changed between phases after ignoring serial, GDB, monitor and pause flags");
            int state=PreparationOperation(1,nil);
            if(state==1 || state==4) state=PreparationOperation(2,nil);
            if(state!=2 && state!=3) {
                return PreparationRefuse([NSString stringWithFormat:@"retained VM checkpoint refused (state=%d)",state]);
            }
            int resumed=PreparationOperation(3,machine[@"kboot"]);
            if(resumed!=1) {
                return PreparationRefuse([NSString stringWithFormat:@"retained VM reset/resume refused (state=%d)",resumed]);
            }
            PreparationMachine=machine;
            fprintf(stderr,"[IPSW-PREPARE-ADMISSION] phase=reused fixed-identity=match normalized-argv=%lu\n",(unsigned long)fixed.count);
            return 1;
        }
        if (atomic_exchange(&FirmwareEngineClaimed,true)) return PreparationRefuse(@"this app process already initialized another firmware engine");
        PreparationArguments=args.copy; PreparationMachine=machine; PreparationFixedArguments=fixed.copy;
        fprintf(stderr,"[IPSW-PREPARE-ADMISSION] phase=initial fixed-identity=accepted normalized-argv=%lu\n",(unsigned long)fixed.count);
        pthread_attr_t attr;pthread_attr_init(&attr);pthread_attr_setstacksize(&attr,8*1024*1024);
        pthread_attr_setdetachstate(&attr,PTHREAD_CREATE_DETACHED);
        pthread_t thread;void *context=(__bridge_retained void *)args;
        int result=pthread_create(&thread,&attr,PreparationRunEngine,context);pthread_attr_destroy(&attr);
        if(result) { CFBridgingRelease(context); return PreparationRefuse([NSString stringWithFormat:@"could not create interpreter thread (pthread error %d)",result]); }
        // -S/GDB n72 preparation is allowed to start paused. The handoff
        // callback will continue it. Do not implicitly resume it here.
        for(NSUInteger i=0;i<2400;i++) {
            if(qemu_ios_ui_ready()) return 1;
            int exitCode=atomic_load(&PreparationEngineExit);
            if(exitCode) return PreparationRefuse([NSString stringWithFormat:@"interpreter exited during initialization (status=%d)",exitCode]);
            usleep(50000);
        } return PreparationRefuse(@"interpreter did not initialize QEMU before the 120-second startup limit");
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
