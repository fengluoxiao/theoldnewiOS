// GPL-2.0-or-later. Identity contracts for phases that reuse one QEMU machine.
// Keep storage/device/TCI options invariant; ignore output and boot-control
// endpoints that legitimately change between normal and restore-ramdisk boots.
static NSArray<NSString *> *PreparationNormalizeArguments(NSArray<NSString *> *args);
static NSDictionary *PreparationMachineIdentity(NSDictionary *machine);

static NSArray<NSString *> *PreparationNormalizeArguments(NSArray<NSString *> *args) {
    NSMutableArray<NSString *> *fixed=[NSMutableArray arrayWithCapacity:args.count];
    for(NSUInteger i=0;i<args.count;i++) {
        NSString *arg=args[i];
        // argv[0] is only a displayed program name, not a QEMU machine option.
        if(i==0) continue;
        // Serial, GDB and HMP monitor endpoints are per-boot diagnostics/control.
        if([@[@"-serial",@"-gdb",@"-monitor"] containsObject:arg]) {
            if(i+1>=args.count) return nil;
            i++;
            continue;
        }
        if([@[@"-S",@"-no-shutdown",@"-no-reboot"] containsObject:arg]) continue;
        [fixed addObject:arg];
    }
    return fixed.copy;
}

static NSDictionary *PreparationMachineIdentity(NSDictionary *machine) {
    NSMutableDictionary *identity=machine.mutableCopy;
    // n88 supplies kboot at each cold reset; n72's restore ramdisk has a
    // different kernel command line. All backing stores and hardware IDs stay.
    [identity removeObjectForKey:@"kboot"];
    [identity removeObjectForKey:@"boot-args"];
    return identity.copy;
}
