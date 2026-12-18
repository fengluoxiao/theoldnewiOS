/* Isolated Foundation check of permitted phase changes and retained identity. */
#import <Foundation/Foundation.h>
#include <assert.h>
#include <stdio.h>
#include <sys/un.h>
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
        NSString *baseNOR=@"/device/nor.bin";
        NSString *writableNOR=@"/work/nor.rw";
        assert(![baseNOR isEqual:writableNOR]);
        assert(sizeof(((struct sockaddr_un *)0)->sun_path) > strlen("/private/var/mobile/Containers/Data/Application/EB6AF7B2-5F7B-48E1-8DAF-B4E9186F4470/tmp/g.sock"));
        NSArray *normal=@[@"LightTouchMac",@"-M",[NSString stringWithFormat:@"n72,nand=/device/nand,nor=%@,nor-rw=%@,boot-args=serial=3",baseNOR,writableNOR],@"-accel",@"tcg,thread=single,tb-size=64",@"-m",@"128M",@"-display",@"none",@"-no-shutdown",@"-audio",@"driver=none",@"-monitor",@"none",@"-serial",@"file:/work/seal.log"];
        NSArray *keybag=@[@"LightTouchDevice",@"-M",[NSString stringWithFormat:@"n72,nand=/device/nand,nor=%@,nor-rw=%@,boot-args=rd=md0 serial=3 debug=0x8",baseNOR,writableNOR],@"-accel",@"tcg,thread=single,tb-size=64",@"-m",@"128M",@"-display",@"none",@"-audio",@"driver=none",@"-monitor",@"none",@"-serial",@"file:/work/keybag.log",@"-gdb",@"unix:/work/one.sock,server=on,wait=off",@"-S"];
        NSArray *a=NormalizedBootArguments(normal);
        NSArray *b=NormalizedBootArguments(keybag);
        assert(a && b && [a isEqual:b]);
        assert(!PreparationNormalizeArguments(@[@"-accel",@"tcg",@"-serial"]));
        NSDictionary *first=@{@"nand":@"/device/nand",@"nor":baseNOR,@"nor-rw":writableNOR,@"aes-uid":@"hardware",@"wifi-mac":@"02:11:22:33:44:55",@"bt-mac":@"02:aa:bb:cc:dd:ee",@"ecid":@"0x1234",@"boot-args":@"normal",@"kboot":@"kernel-a"};
        NSDictionary *second=@{@"nand":@"/device/nand",@"nor":baseNOR,@"nor-rw":writableNOR,@"aes-uid":@"hardware",@"wifi-mac":@"02:11:22:33:44:55",@"bt-mac":@"02:aa:bb:cc:dd:ee",@"ecid":@"0x1234",@"boot-args":@"ramdisk",@"kboot":@"kernel-b"};
        assert([PreparationMachineIdentity(first) isEqual:PreparationMachineIdentity(second)]);
        NSMutableDictionary *different=second.mutableCopy;different[@"nand"]=@"/other/nand";
        assert(![PreparationMachineIdentity(first) isEqual:PreparationMachineIdentity(different)]);
        different=second.mutableCopy;different[@"aes-uid"]=@"other-device";
        assert(![PreparationMachineIdentity(first) isEqual:PreparationMachineIdentity(different)]);
        puts("Preparation phase argv and retained machine identity contracts passed.");
    }
    return 0;
}
