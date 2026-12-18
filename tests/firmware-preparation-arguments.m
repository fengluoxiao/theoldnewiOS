/* Isolated Foundation check of permitted phase changes and retained identity. */
#import <Foundation/Foundation.h>
#include <assert.h>
#include <stdio.h>
#import "../firmware/ios/IPSWPreparationArguments.inc"

static NSArray *NormalizedBootArguments(NSArray<NSString *> *argv) {
    NSUInteger index=[argv indexOfObject:@"-M"];
    if(index==NSNotFound || index+1>=argv.count) return nil;
    NSMutableArray *options=argv.mutableCopy;
    [options removeObjectsInRange:NSMakeRange(index,2)];
    return PreparationNormalizeArguments(options);
}

int main(void) {
    @autoreleasepool {
        NSArray *normal=@[@"LightTouchMac",@"-M",@"n72,nand=/device/nand,nor=/device/nor.bin,nor-rw=/device/nor.bin,boot-args=serial=3",@"-accel",@"tcg,thread=single,tb-size=64",@"-m",@"128M",@"-display",@"none",@"-no-shutdown",@"-audio",@"driver=none",@"-monitor",@"none",@"-serial",@"file:/work/seal.log"];
        NSArray *keybag=@[@"LightTouchDevice",@"-M",@"n72,nand=/device/nand,nor=/device/nor,nor-rw=/device/nor.bin,boot-args=rd=md0 serial=3 debug=0x8",@"-accel",@"tcg,thread=single,tb-size=64",@"-m",@"128M",@"-display",@"none",@"-audio",@"driver=none",@"-monitor",@"none",@"-serial",@"file:/work/keybag.log",@"-gdb",@"unix:/work/one.sock,server=on,wait=off",@"-S"];
        NSArray *a=NormalizedBootArguments(normal);
        NSArray *b=NormalizedBootArguments(keybag);
        assert(a && b && [a isEqual:b]);
        assert(!PreparationNormalizeArguments(@[@"-accel",@"tcg",@"-serial"]));
        NSDictionary *first=@{@"nand":@"/device/nand",@"nor":@"/device/nor.bin",@"nor-rw":@"/device/nor.bin",@"aes-uid":@"hardware",@"boot-args":@"normal",@"kboot":@"kernel-a"};
        NSDictionary *second=@{@"nand":@"/device/nand",@"nor":@"/device/nor.bin",@"nor-rw":@"/device/nor.bin",@"aes-uid":@"hardware",@"boot-args":@"ramdisk",@"kboot":@"kernel-b"};
        assert([PreparationMachineIdentity(first) isEqual:PreparationMachineIdentity(second)]);
        NSMutableDictionary *different=second.mutableCopy;different[@"nand"]=@"/other/nand";
        assert(![PreparationMachineIdentity(first) isEqual:PreparationMachineIdentity(different)]);
        different=second.mutableCopy;different[@"aes-uid"]=@"other-device";
        assert(![PreparationMachineIdentity(first) isEqual:PreparationMachineIdentity(different)]);
        puts("Preparation phase argv and retained machine identity contracts passed.");
    }
    return 0;
}
