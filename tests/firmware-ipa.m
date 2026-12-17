#import <Foundation/Foundation.h>
#include <assert.h>
#include <stdio.h>
#import "miniz.h"
#import "../firmware/ios/ZIPPath.h"
static NSError *Failure(NSString *reason) {return [NSError errorWithDomain:@"IPAContract" code:1 userInfo:@{NSLocalizedDescriptionKey:reason}];}
#import "../firmware/ios/GuestIPAArchive.inc"
#import "../firmware/ios/GuestIPASigning.inc"
static NSData *ZipData(mz_zip_archive *zip,const char *path){
    size_t size=0;void *p=mz_zip_reader_extract_file_to_heap(zip,path,&size,0);assert(p);
    return [NSData dataWithBytesNoCopy:p length:size freeWhenDone:YES];
}
static void CheckSeal(NSData *data,NSData *resources,BOOL preservedOriginalSlots){
    const uint8_t *b=data.bytes;NSUInteger pos=IPAWord(b,NO)==0xfeedfacf?32:28,offset=0;
    for(unsigned i=0;i<IPAWord(b+16,NO);i++){if(IPAWord(b+pos,NO)==0x1d)offset=IPAWord(b+pos+8,NO);pos+=IPAWord(b+pos+4,NO);}
    assert(offset && offset<data.length);const uint8_t *sig=b+offset;
    unsigned n=IPAWord(sig+8,YES),where=0;for(unsigned i=0;i<n;i++)if(IPAWord(sig+12+i*8,YES)==0)where=IPAWord(sig+16+i*8,YES);
    assert(where);const uint8_t *cd=sig+where;unsigned hashes=IPAWord(cd+16,YES),slots=IPAWord(cd+28,YES),limit=IPAWord(cd+32,YES);
    assert(IPAWord(cd+12,YES)==2 && IPAWord(cd+24,YES)==5 && cd[36]==20 && cd[37]==1 && cd[39]==12 && limit==offset);
    unsigned char digest[20];CC_SHA1(resources.bytes,(CC_LONG)resources.length,digest);assert(!memcmp(digest,cd+hashes-60,20));
    for(unsigned special=2;special<=5;special++)if(special!=3){
        BOOL found=NO;
        for(unsigned i=0;i<n;i++)if(IPAWord(sig+12+i*8,YES)==special){
            unsigned off=IPAWord(sig+16+i*8,YES),len=IPAWord(sig+off+4,YES);CC_SHA1(sig+off,len,digest);
            assert(!memcmp(digest,cd+hashes-special*20,20));found=YES;
        }
        if(!found){
            fprintf(stderr,"Missing preserved superblob slot=%u count=%u indexed=",special,n);
            for(unsigned i=0;i<n;i++)fprintf(stderr,"%s%u",i?",":"",IPAWord(sig+12+i*8,YES));
            fputc('\n',stderr);
        }
        assert(found==preservedOriginalSlots);
    }
    for(unsigned i=0;i<slots;i++){CC_SHA1(b+i*4096,MIN(4096u,limit-i*4096),digest);assert(!memcmp(digest,cd+hashes+i*20,20));}
}
int main(int argc,char **argv) { @autoreleasepool {
    assert(argc==2);NSURL *root=[NSURL fileURLWithPath:@(argv[1])];unsigned n=0;
    for(NSURL *file in [NSFileManager.defaultManager contentsOfDirectoryAtURL:root includingPropertiesForKeys:nil options:0 error:nil]) {
        NSError *error=nil;NSDictionary *info=GuestIPAMetadata(file,@"3.1.3",&error);
        if([@[@"valid.ipa",@"seal-source.ipa"] containsObject:file.lastPathComponent])assert(info && !error && [info[@"CFBundleIdentifier"] isEqual:@"example.fixture"]);
        else assert(!info && error);
        if([@[@"truncated.ipa",@"empty.ipa",@"not-zip.ipa"] containsObject:file.lastPathComponent])
            assert([error.domain isEqual:@"OldNewFirmware.IPA"] && [error.userInfo[@"stage"] isEqual:@"解析 IPA 压缩目录"] && error.userInfo[@"bytes"]);
        n++;
    }assert(n==9);
    NSError *missing=nil;assert(!GuestIPAMetadata([root URLByAppendingPathComponent:@"missing.ipa"],@"3.1.3",&missing));
    NSError *underlying=missing.userInfo[NSUnderlyingErrorKey];assert([underlying.domain isEqual:NSPOSIXErrorDomain]);
    NSURL *source=[root URLByAppendingPathComponent:@"seal-source.ipa"],*result=[root.URLByDeletingLastPathComponent URLByAppendingPathComponent:@"seal-result.ipa"];
    NSData *before=[NSData dataWithContentsOfURL:source];NSError *error=nil;
    NSDictionary *info=GuestIPAMetadata(source,@"3.1.3",&error);assert(info && !error);
    NSURL *repaired=IPAPrepareResourceSeal(source,result,info,^BOOL{return NO;},&error);
    if(!repaired || error)fprintf(stderr,"Resource-seal fixture failed: %s\n",error.localizedDescription.UTF8String ?: "no diagnostic");
    assert([repaired isEqual:result] && !error);
    assert([before isEqual:[NSData dataWithContentsOfURL:source]]);
    mz_zip_archive zip={0},old={0};assert(mz_zip_reader_init_file(&zip,result.fileSystemRepresentation,0));
    assert(mz_zip_reader_init_file(&old,source.fileSystemRepresentation,0));
    NSData *resources=ZipData(&zip,"Payload/Fixture.app/_CodeSignature/CodeResources");
    NSData *executable=ZipData(&zip,"Payload/Fixture.app/Fixture"),*original=ZipData(&old,"Payload/Fixture.app/Fixture");
    CheckSeal(executable,resources,YES);
    assert([ZipData(&zip,"outside.txt") isEqual:ZipData(&old,"outside.txt")]);
    NSDictionary *manifest=[NSPropertyListSerialization propertyListWithData:resources options:0 format:nil error:nil];
    NSData *asset=ZipData(&zip,"Payload/Fixture.app/asset.txt");unsigned char hash[20];CC_SHA1(asset.bytes,(CC_LONG)asset.length,hash);
    assert([manifest[@"files"][@"asset.txt"] isEqual:[NSData dataWithBytes:hash length:20]]);
    assert([manifest[@"rules"][@"Info.plist"][@"omit"] boolValue] && [manifest[@"rules"][@"ResourceRules.plist"][@"omit"] boolValue]);
    mz_zip_archive_file_stat st;assert(mz_zip_reader_file_stat(&zip,mz_zip_reader_locate_file(&zip,"Payload/Fixture.app/Fixture",NULL,0),&st));
    assert(((st.m_external_attr>>16)&0111)==0111);
    const uint8_t *o=original.bytes,*e=executable.bytes;NSUInteger pos=28;
    for(unsigned i=0;i<IPAWord(o+16,NO);i++){
        if(IPAWord(o+pos,NO)==1){unsigned sections=IPAWord(o+pos+48,NO);for(unsigned j=0;j<sections;j++){
            const uint8_t *s=o+pos+56+j*68;if(!memcmp(s,"__text\0",7)){unsigned off=IPAWord(s+40,NO),size=IPAWord(s+36,NO);assert(!memcmp(o+off,e+off,size));}
        }}pos+=IPAWord(o+pos+4,NO);
    }
    mz_zip_reader_end(&old);mz_zip_reader_end(&zip);
    // Same signer covers both ARM32 slices of a universal image and ARM64 headers.
    NSMutableData *fat=[NSMutableData dataWithLength:4096];IPASetWord(fat,0,0xcafebabe,YES);IPASetWord(fat,4,2,YES);
    NSMutableData *arm7=original.mutableCopy;IPASetWord(arm7,8,9,NO);
    NSArray *slices=@[original,arm7];
    for(unsigned i=0;i<2;i++){
        NSUInteger start=(fat.length+4095)&~(NSUInteger)4095;fat.length=start;
        IPASetWord(fat,8+i*20,12,YES);IPASetWord(fat,12+i*20,i?9:6,YES);IPASetWord(fat,16+i*20,(uint32_t)start,YES);
        IPASetWord(fat,20+i*20,(uint32_t)[slices[i] length],YES);IPASetWord(fat,24+i*20,12,YES);[fat appendData:slices[i]];
    }
    NSData *fatSeal=IPASignMachO(fat,@"example.fixture",nil,resources,&error);assert(fatSeal && !error);
    assert(!IPAMachOResourceRequired(fatSeal,resources,YES));
    assert(IPAMachOResourceRequired(fatSeal,nil,NO));
    for(unsigned i=0;i<2;i++){
        const uint8_t *b=fatSeal.bytes;unsigned off=IPAWord(b+16+i*20,YES),length=IPAWord(b+20+i*20,YES);
        CheckSeal([fatSeal subdataWithRange:NSMakeRange(off,length)],resources,YES);
    }
    NSMutableData *wide=[NSMutableData dataWithLength:16384];
    uint32_t head[]={0xfeedfacf,0x100000c,0,2,2,144,0,0};memcpy(wide.mutableBytes,head,sizeof(head));
    for(unsigned i=0;i<2;i++){
        NSUInteger p=32+i*72;IPASetWord(wide,p,0x19,NO);IPASetWord(wide,p+4,72,NO);
        memcpy((uint8_t *)wide.mutableBytes+p+8,i?"__LINKEDIT":"__TEXT",i?10:6);
        uint64_t addr=0x100000000ull+(i?0x3000:0),size=i?0x1000:0x3000,off=i?0x3000:0;
        memcpy((uint8_t *)wide.mutableBytes+p+24,&addr,8);memcpy((uint8_t *)wide.mutableBytes+p+32,&size,8);
        memcpy((uint8_t *)wide.mutableBytes+p+40,&off,8);memcpy((uint8_t *)wide.mutableBytes+p+48,&size,8);
    }
    NSData *wideSeal=IPASignMachO(wide,@"example.fixture",nil,resources,&error);assert(wideSeal && !error);CheckSeal(wideSeal,resources,NO);
    assert([IPAPrepareResourceSeal(result,[root.URLByDeletingLastPathComponent URLByAppendingPathComponent:@"unused.ipa"],info,^BOOL{return NO;},&error) isEqual:result]);
    [NSFileManager.defaultManager removeItemAtURL:result error:nil];
    puts("Offline IPA metadata contracts pass: payload/executable, traversal, multiple apps, minimum OS, missing/empty/not-ZIP/truncated diagnostics.");
    puts("Offline IPA resource repair passes: source/archive members/instructions preserved, resource and code page hashes valid, permissions retained and repeat preparation idempotent.");
}return 0;}
