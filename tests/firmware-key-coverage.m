/* Offline Foundation contract using byte-hash-pinned Apple BuildManifest excerpts. No IPSW is decrypted or booted. */
#import <Foundation/Foundation.h>
#import <assert.h>
#import <stdio.h>
#import "../firmware/ios/FirmwareKeyCoverage.inc"

int main(void) {
    @autoreleasepool {
        NSData *keyData = [NSData dataWithContentsOfFile:@PUBLIC_N42_KEYS_PATH];
        NSData *manifestData = [NSData dataWithContentsOfFile:@PUBLIC_N42_MANIFEST_PATH];
        assert(keyData && manifestData);
        NSDictionary *keyRoot = [NSJSONSerialization JSONObjectWithData:keyData options:0 error:nil];
        NSDictionary *manifestRoot = [NSJSONSerialization JSONObjectWithData:manifestData options:0 error:nil];
        NSDictionary *entries = keyRoot[@"entries"], *fixtures = manifestRoot[@"fixtures"];
        NSDictionary *digests = @{@"11D257":@"8954448abc537c3a958c19f4a24f827fffc46125283d9e1255e9d71eb8b17d2a",
            @"12H321":@"b89d57d025e380799e609b6e3345617a817bcc7ad2c3a7892ec822dc84a4d652",
            @"13G36":@"49530abb4bdc39d231d4696f7df1fa41552dfa9bda71deda621cd91d9b363ce0"};
        NSDictionary *versions = @{@"11D257":@"7.1.2", @"12H321":@"8.4.1", @"13G36":@"9.3.5"};
        NSArray *expected = @[@"AppleLogo", @"BasebandFirmware", @"BatteryCharging0", @"BatteryCharging1",
            @"BatteryFull", @"BatteryLow0", @"BatteryLow1", @"BatteryPlugin", @"DeviceTree", @"KernelCache",
            @"LLB", @"OS", @"RecoveryMode", @"RestoreDeviceTree", @"RestoreKernelCache", @"RestoreLogo",
            @"RestoreRamDisk", @"iBEC", @"iBSS", @"iBoot"];
        assert(fixtures.count == 3);
        for (NSString *build in @[@"11D257", @"12H321", @"13G36"]) {
            NSDictionary *fixture = fixtures[build];
            NSDictionary *identity = fixture[@"identity"];
            NSDictionary *manifest = identity[@"Manifest"];
            NSDictionary *keys = entries[[NSString stringWithFormat:@"iPhone5,2 %@", build]][@"keys"];
            assert([fixture[@"manifest_sha256"] isEqual:digests[build]]);
            assert([fixture[@"product_version"] isEqual:versions[build]]);
            assert([fixture[@"product_build"] isEqual:build]);
            assert([fixture[@"supported_product_types"] isEqual:@[@"iPhone5,2"]]);
            assert([identity[@"Info"][@"DeviceClass"] isEqual:@"n42ap"]);
            assert([identity[@"Info"][@"RestoreBehavior"] isEqual:@"Erase"]);
            assert(manifest.count == expected.count);
            assert([[NSSet setWithArray:manifest.allKeys] isEqual:[NSSet setWithArray:expected]]);
            assert(keys.count == 17);

            NSDictionary *full = IPSWN42KeyCoverage(identity, build, keys);
            assert([full[@"status"] isEqual:@"AP/RootFS key 覆盖检查通过"]);
            assert([full[@"apCovered"] unsignedIntegerValue] == 15);
            assert([full[@"apRequired"] unsignedIntegerValue] == 15);
            assert([full[@"matchedComponents"] count] == 15);
            assert([full[@"missingComponents"] count] == 0);
            assert([full[@"duplicateAliases"] count] == 3);
            for (NSDictionary *alias in full[@"duplicateAliases"])
                assert([alias[@"first"][@"filename"] isEqual:alias[@"duplicate"][@"filename"]]);
            assert([full[@"rootfs"] isEqual:@"VFDecrypt 36 字节密钥已提供"]);
            NSString *basebandFilename = [build isEqual:@"11D257"] ? @"Mav5-6.02.00.Release.bbfw" :
                ([build isEqual:@"12H321"] ? @"Mav5-8.02.00.Release.bbfw" : @"Mav5-10.01.00.Release.bbfw");
            assert([[full[@"baseband"] description] containsString:basebandFilename]);

            NSMutableDictionary *missingLLB = [keys mutableCopy];
            [missingLLB removeObjectForKey:@"llb"];
            NSDictionary *partial = IPSWN42KeyCoverage(identity, build, missingLLB);
            assert([partial[@"apCovered"] unsignedIntegerValue] == 14);
            assert([partial[@"apRequired"] unsignedIntegerValue] == 15);
            assert([partial[@"missingComponents"] count] == 1);
            assert([partial[@"missingComponents"][0][@"component"] isEqual:@"LLB"]);
            NSMutableDictionary *malformedHex = [keys mutableCopy];
            malformedHex[@"llb"] = @{@"key":[@"z" stringByPaddingToLength:64 withString:@"z" startingAtIndex:0],
                @"iv":[@"0" stringByPaddingToLength:32 withString:@"0" startingAtIndex:0]};
            NSDictionary *badHex = IPSWN42KeyCoverage(identity, build, malformedHex);
            assert([badHex[@"apCovered"] unsignedIntegerValue] == 14);
            assert([badHex[@"apRequired"] unsignedIntegerValue] == 15);
            assert([badHex[@"missingComponents"] count] == 1);

            NSMutableDictionary *badRootfs = [keys mutableCopy];
            badRootfs[@"rootfs"] = @{@"iv":@"abcd"};
            NSDictionary *noRootfs = IPSWN42KeyCoverage(identity, build, badRootfs);
            assert([noRootfs[@"apCovered"] unsignedIntegerValue] == 15);
            assert([noRootfs[@"rootfs"] isEqual:@"缺少 VFDecrypt 密钥"]);
            assert([noRootfs[@"status"] isEqual:@"存在 AP/RootFS key 缺口"]);

            NSMutableDictionary *ambiguous = [NSMutableDictionary dictionaryWithDictionary:identity];
            NSMutableDictionary *ambiguousManifest = [manifest mutableCopy];
            ambiguousManifest[@"RestoreDeviceTree"] = @{@"Info":@{@"Path":@"Firmware/other-device-tree.img3"}};
            ambiguous[@"Manifest"] = ambiguousManifest;
            NSDictionary *ambiguousCoverage = IPSWN42KeyCoverage(ambiguous, build, keys);
            assert([ambiguousCoverage[@"apRequired"] unsignedIntegerValue] == 16);
            assert([ambiguousCoverage[@"apCovered"] unsignedIntegerValue] == 15);
            assert([ambiguousCoverage[@"missingComponents"] count] == 1);

            NSMutableDictionary *wrong = [identity mutableCopy];
            NSMutableDictionary *wrongInfo = [identity[@"Info"] mutableCopy];
            wrongInfo[@"RestoreBehavior"] = @"Update";
            wrong[@"Info"] = wrongInfo;
            assert([[IPSWN42KeyCoverage(wrong, build, keys)[@"status"] description]
                isEqual:@"BuildManifest identity 与 n42ap Erase 不符"]);
        }
        NSDictionary *unsupported = IPSWN42KeyCoverage(fixtures[@"13G36"][@"identity"], @"10B329",
            entries[@"iPhone5,2 13G36"][@"keys"]);
        assert([unsupported[@"status"] isEqual:@"此版本没有内置的 n42ap 公开密钥集"]);
        puts("Pinned Apple N42 manifest/key coverage passed: 3 real identities, 15 unique AP components, 3 same-file aliases, missing-key denominator, ambiguity, RootFS and Baseband. No IPSW decrypted.");
    }
    return 0;
}
