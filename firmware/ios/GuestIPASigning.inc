// GPL-2.0-or-later. Ad-hoc signing of private installation copies for the guest.
// Keeps executable instructions/entitlements; no host execution or app-specific edits.
#import <CommonCrypto/CommonDigest.h>
static uint32_t IPAWord(const uint8_t *p,BOOL big){uint32_t x;memcpy(&x,p,4);return big?__builtin_bswap32(x):x;}
static void IPASetWord(NSMutableData *d,NSUInteger p,uint32_t x,BOOL big){if(big)x=__builtin_bswap32(x);memcpy((uint8_t *)d.mutableBytes+p,&x,4);}
static void IPADigest(NSMutableData *d,NSUInteger p,NSData *source){if(source)CC_SHA1(source.bytes,(CC_LONG)source.length,(uint8_t *)d.mutableBytes+p);}
static NSData *IPASignMachO(NSData *input,NSString *identifier,NSData *info,NSData *resources,NSError **error) {
    const uint8_t *raw=input.bytes;NSUInteger length=input.length;
    if(length<28 || length>256*1024*1024){*error=Failure(@"安装副本的 Mach-O 长度无效");return nil;}
    uint32_t fat=IPAWord(raw,YES);
    if(fat==0xcafebabe || fat==0xbebafeca) {
        BOOL big=fat==0xcafebabe;uint32_t n=IPAWord(raw+4,big);
        if(!n || n>16 || 8+n*20>length){*error=Failure(@"无效的多架构 Mach-O");return nil;}
        NSMutableData *out=[NSMutableData dataWithLength:8+n*20];IPASetWord(out,0,0xcafebabe,YES);IPASetWord(out,4,n,YES);
        for(uint32_t i=0;i<n;i++) {
            NSUInteger a=8+i*20;uint32_t off=IPAWord(raw+a+8,big),size=IPAWord(raw+a+12,big),align=IPAWord(raw+a+16,big);
            if(align>20 || off>length || size>length-off){*error=Failure(@"多架构切片越界");return nil;}
            NSData *slice=IPASignMachO([input subdataWithRange:NSMakeRange(off,size)],identifier,info,resources,error);if(!slice)return nil;
            NSUInteger step=(NSUInteger)1<<align,start=(out.length+step-1)&~(step-1);
            if(start+slice.length>256*1024*1024){*error=Failure(@"多架构安装副本过大");return nil;}
            out.length=start;[out appendData:slice];
            IPASetWord(out,a,IPAWord(raw+a,big),YES);IPASetWord(out,a+4,IPAWord(raw+a+4,big),YES);
            IPASetWord(out,a+8,(uint32_t)start,YES);IPASetWord(out,a+12,(uint32_t)slice.length,YES);IPASetWord(out,a+16,align,YES);
        }return out;
    }
    uint32_t magic=IPAWord(raw,NO);BOOL wide=magic==0xfeedfacf;NSUInteger header=wide?32:28;
    if((magic!=0xfeedface && !wide) || length<header){*error=Failure(@"安装副本包含不支持的 Mach-O 字节序");return nil;}
    uint32_t cpu=IPAWord(raw+4,NO);if(cpu!=12 && cpu!=0x100000c){*error=Failure(@"安装副本包含非 ARM 架构");return nil;}
    uint32_t count=IPAWord(raw+16,NO),commands=IPAWord(raw+20,NO);
    if(commands>length-header || count>commands/8){*error=Failure(@"Mach-O 加载命令越界");return nil;}
    NSUInteger pos=header,signature=NSNotFound,link=NSNotFound,first=length;BOOL linkWide=NO;
    NSMutableDictionary<NSNumber *,NSData *> *preserved=[NSMutableDictionary dictionary];
    for(uint32_t i=0;i<count;i++) {
        if(pos+8>header+commands){*error=Failure(@"Mach-O 命令头不完整");return nil;}
        uint32_t cmd=IPAWord(raw+pos,NO),size=IPAWord(raw+pos+4,NO);
        if(size<8 || size>header+commands-pos){*error=Failure(@"Mach-O 命令长度无效");return nil;}
        if(cmd==1 || cmd==0x19) {
            BOOL w=cmd==0x19;NSUInteger base=w?72:56,section=w?80:68;
            if(size<base){*error=Failure(@"Mach-O 段头不完整");return nil;}
            if(!memcmp(raw+pos+8,"__LINKEDIT\0",11)){link=pos;linkWide=w;}
            uint32_t n=IPAWord(raw+pos+(w?64:48),NO);
            if(n>(size-base)/section){*error=Failure(@"Mach-O 节表越界");return nil;}
            for(uint32_t j=0;j<n;j++){uint32_t off=IPAWord(raw+pos+base+j*section+(w?48:40),NO);if(off)first=MIN(first,off);}
        }
        if(cmd==0x1d && size==16)signature=pos;
        pos+=size;
    }
    if(link==NSNotFound){*error=Failure(@"Mach-O 缺少链接数据段");return nil;}
    NSUInteger codeLength=length;
    if(signature!=NSNotFound) {
        uint32_t off=IPAWord(raw+signature+8,NO),size=IPAWord(raw+signature+12,NO);
        if(off>length || size!=length-off || off<header+commands){*error=Failure(@"原签名不在文件末尾，无法安全重签");return nil;}
        codeLength=off;
        if(size>=12 && IPAWord(raw+off,YES)==0xfade0cc0) {
            uint32_t n=IPAWord(raw+off+8,YES);
            fprintf(stderr,"[GUEST-IPA-SIGN] original-superblob offset=%u size=%u count=%u magic=0x%08x\n",off,size,n,IPAWord(raw+off,YES));
            if(n>(size-12)/8){*error=Failure(@"原签名索引越界");return nil;}
            for(uint32_t j=0;j<n;j++) {
                uint32_t slot=IPAWord(raw+off+12+j*8,YES);
                fprintf(stderr,"[GUEST-IPA-SIGN] original-superblob-index=%u slot=%u offset=%u\n",j,slot,IPAWord(raw+off+16+j*8,YES));
                if(slot!=2 && slot!=4 && slot!=5)continue;
                uint32_t e=IPAWord(raw+off+16+j*8,YES);
                if(e>size || size-e<8){*error=Failure(@"原权限签名越界");return nil;}
                uint32_t el=IPAWord(raw+off+e+4,YES);
                if(el<8 || el>size-e){*error=Failure(@"原权限数据长度无效");return nil;}
                preserved[@(slot)]=[input subdataWithRange:NSMakeRange(off+e,el)];
            }
        }
    } else if(header+commands+16>first){*error=Failure(@"Mach-O 没有签名命令的预留空间");return nil;}
    NSMutableData *out=[[input subdataWithRange:NSMakeRange(0,codeLength)] mutableCopy];
    if(signature==NSNotFound){signature=header+commands;IPASetWord(out,16,count+1,NO);IPASetWord(out,20,commands+16,NO);}
    NSUInteger offset=(out.length+15)&~(NSUInteger)15;out.length=offset;
    NSData *ident=[identifier dataUsingEncoding:NSUTF8StringEncoding];if(!ident.length || ident.length>1024){*error=Failure(@"签名标识无效");return nil;}
    NSUInteger special=5,prefix=(44+ident.length+1+3)&~(NSUInteger)3;
    NSUInteger slots=(offset+4095)/4096,hashOffset=prefix+special*20,cdSize=hashOffset+slots*20;
    NSArray<NSNumber *> *preservedSlots=@[@2,@4,@5];NSUInteger indexes=1;
    for(NSNumber *slot in preservedSlots)if(preserved[slot])indexes++;
    NSUInteger cdStart=12+indexes*8,total=cdStart+cdSize;
    for(NSNumber *slot in preservedSlots)total+=preserved[slot].length;
    NSUInteger padded=(total+15)&~(NSUInteger)15;
    IPASetWord(out,signature,0x1d,NO);IPASetWord(out,signature+4,16,NO);IPASetWord(out,signature+8,(uint32_t)offset,NO);IPASetWord(out,signature+12,(uint32_t)padded,NO);
    if(linkWide) {
        uint64_t fileOff;memcpy(&fileOff,raw+link+40,8);if(fileOff>offset){*error=Failure(@"链接数据段偏移无效");return nil;}
        uint64_t bytes=offset+padded-fileOff,vm=(bytes+16383)&~(uint64_t)16383;
        memcpy((uint8_t *)out.mutableBytes+link+32,&vm,8);memcpy((uint8_t *)out.mutableBytes+link+48,&bytes,8);
    } else {
        uint32_t fileOff=IPAWord(raw+link+32,NO);if(fileOff>offset){*error=Failure(@"链接数据段偏移无效");return nil;}
        uint32_t bytes=(uint32_t)(offset+padded-fileOff);IPASetWord(out,link+28,(bytes+4095)&~4095u,NO);IPASetWord(out,link+36,bytes,NO);
    }
    NSMutableData *blob=[NSMutableData dataWithLength:padded];
    IPASetWord(blob,0,0xfade0cc0,YES);IPASetWord(blob,4,(uint32_t)total,YES);IPASetWord(blob,8,(uint32_t)indexes,YES);
    IPASetWord(blob,12,0,YES);IPASetWord(blob,16,(uint32_t)cdStart,YES);
    uint32_t fields[]={0xfade0c02,(uint32_t)cdSize,0x20001,2,(uint32_t)hashOffset,44,(uint32_t)special,(uint32_t)slots,(uint32_t)offset};
    for(unsigned i=0;i<9;i++)IPASetWord(blob,cdStart+i*4,fields[i],YES);
    uint8_t *b=blob.mutableBytes;b[cdStart+36]=20;b[cdStart+37]=1;b[cdStart+39]=12;
    memcpy(b+cdStart+44,ident.bytes,ident.length);
    IPADigest(blob,cdStart+hashOffset-20,info);IPADigest(blob,cdStart+hashOffset-60,resources);
    NSUInteger entryOffset=cdStart+cdSize,index=1;
    for(NSNumber *slot in preservedSlots) {
        NSData *entry=preserved[slot];if(!entry)continue;
        IPASetWord(blob,12+index*8,slot.unsignedIntValue,YES);
        IPASetWord(blob,16+index*8,(uint32_t)entryOffset,YES);
        CC_SHA1(entry.bytes,(CC_LONG)entry.length,(uint8_t *)blob.mutableBytes+cdStart+hashOffset-slot.unsignedIntegerValue*20);
        memcpy((uint8_t *)blob.mutableBytes+entryOffset,entry.bytes,entry.length);
        entryOffset+=entry.length;index++;
    }
    for(NSUInteger i=0;i<slots;i++)CC_SHA1((uint8_t *)out.bytes+i*4096,(CC_LONG)MIN((NSUInteger)4096,offset-i*4096),b+cdStart+hashOffset+i*20);
    [out appendData:blob];return out;
}
typedef struct { CC_SHA1_CTX hash; } IPAResourceHash;
static size_t IPAHashWrite(void *opaque,mz_uint64 off,const void *bytes,size_t count){(void)off;CC_SHA1_Update(&((IPAResourceHash *)opaque)->hash,bytes,(CC_LONG)count);return count;}
static BOOL IPAMachOResourceRequired(NSData *data,NSData *resources,BOOL hasResources) {
    const uint8_t *raw=data.bytes;NSUInteger size=data.length;if(size<28)return YES;
    uint32_t magic=IPAWord(raw,NO),fatMagic=IPAWord(raw,YES);
    if(fatMagic==0xbebafeca || fatMagic==0xcafebabe) {
        if(size<8)return YES;BOOL big=fatMagic==0xcafebabe;uint32_t fatCount=IPAWord(raw+4,big);
        if(!fatCount || fatCount>16 || size<8+fatCount*20)return YES;
        for(uint32_t i=0;i<fatCount;i++) {
            NSUInteger offset=IPAWord(raw+8+i*20+8,big),slice=IPAWord(raw+8+i*20+12,big);
            if(offset>size || slice>size-offset || IPAMachOResourceRequired([data subdataWithRange:NSMakeRange(offset,slice)],resources,hasResources))return YES;
        }return NO;
    }
    if(magic!=0xfeedface && magic!=0xfeedfacf)return YES;
    NSUInteger pos=magic==0xfeedface?28:32;uint32_t n=IPAWord(raw+16,NO);
    BOOL foundSignature=NO;
    for(uint32_t i=0;i<n && pos+8<=size;i++) {
        uint32_t cmd=IPAWord(raw+pos,NO),length=IPAWord(raw+pos+4,NO);if(length<8 || length>size-pos)return YES;
        if(cmd==0x1d && length==16) {
            foundSignature=YES;
            uint32_t start=IPAWord(raw+pos+8,NO),bytes=IPAWord(raw+pos+12,NO);
            if(start>size || bytes>size-start || bytes<12)return YES;
            uint32_t count=IPAWord(raw+start+8,YES);if(count>(bytes-12)/8)return YES;
            for(uint32_t j=0;j<count;j++)if(IPAWord(raw+start+12+j*8,YES)==0) {
                uint32_t off=IPAWord(raw+start+16+j*8,YES);if(off>bytes || bytes-off<44)return YES;
                const uint8_t *cd=raw+start+off;uint32_t hashes=IPAWord(cd+16,YES),special=IPAWord(cd+24,YES);unsigned h=cd[36];
                if(special<3 || !h || hashes<special*h || hashes>bytes-off)return YES;
                const uint8_t *resourceHash=cd+hashes-3*h;uint8_t zero[20]={0};
                if(h!=20)return YES;
                if(!hasResources)return memcmp(resourceHash,zero,h)!=0;
                uint8_t digest[20];CC_SHA1(resources.bytes,(CC_LONG)resources.length,digest);
                return memcmp(resourceHash,digest,h)!=0;
            }
        }pos+=length;
    }return !foundSignature;
}
static NSString *IPAEntryName(mz_zip_archive *zip,uint32_t index) {
    char name[1025];mz_uint size=mz_zip_reader_get_filename(zip,index,name,sizeof(name));
    return size && size<=sizeof(name)?[[NSString alloc] initWithBytes:name length:size-1 encoding:NSUTF8StringEncoding]:nil;
}
static BOOL IPAExecutableAttributes(NSURL *url,uint64_t central,NSString *executable,uint32_t attributes) {
    FILE *file=fopen(url.fileSystemRepresentation,"r+b");if(!file)return NO;BOOL ok=YES;uint64_t pos=central;
    for(;;) {
        uint8_t header[46];if(fseeko(file,pos,SEEK_SET) || fread(header,1,46,file)!=46){ok=NO;break;}
        if(IPAWord(header,NO)!=0x02014b50)break;
        uint16_t nameSize,extra,comment;memcpy(&nameSize,header+28,2);memcpy(&extra,header+30,2);memcpy(&comment,header+32,2);
        if(nameSize>1024){ok=NO;break;}char name[1025];if(fread(name,1,nameSize,file)!=nameSize){ok=NO;break;}
        NSString *path=[[NSString alloc] initWithBytes:name length:nameSize encoding:NSUTF8StringEncoding];
        if([path isEqual:executable]) {
            uint16_t unixVersion=0x0314;uint32_t mode=attributes;
            uint32_t permissions=mode>>16;
            if(!(permissions&S_IFMT))permissions=0100755;
            else {if(!S_ISREG(permissions))ok=NO;permissions|=0111;}
            if(!ok)break;
            mode=(permissions<<16)|(mode&0xffff);
            ok=!fseeko(file,pos+4,SEEK_SET) && fwrite(&unixVersion,1,2,file)==2 &&
                !fseeko(file,pos+38,SEEK_SET) && fwrite(&mode,1,4,file)==4;break;
        }
        pos+=46+nameSize+extra+comment;
    }
    if(fclose(file))ok=NO;return ok;
}
static NSURL *IPAPrepareResourceSeal(NSURL *source,NSURL *destination,NSDictionary *info,BOOL (^canceled)(void),NSError **error) {
    mz_zip_archive zip={0},writer={0};if(!mz_zip_reader_init_file(&zip,source.fileSystemRepresentation,0)){*error=Failure(@"无法打开安装副本");return nil;}
    NSString *root=nil;int infoIndex=-1;uint32_t count=mz_zip_reader_get_num_files(&zip);
    for(uint32_t i=0;i<count;i++){mz_zip_archive_file_stat s;if(mz_zip_reader_file_stat(&zip,i,&s)){
        NSString *name=IPAEntryName(&zip,i);if(name.pathComponents.count==3 && [name hasSuffix:@".app/Info.plist"]){root=[name stringByDeletingLastPathComponent];infoIndex=i;break;}
    }}
    NSString *executable=[root stringByAppendingPathComponent:info[@"CFBundleExecutable"]];
    int mainIndex=root?mz_zip_reader_locate_file(&zip,executable.UTF8String,NULL,MZ_ZIP_FLAG_CASE_SENSITIVE):-1;
    mz_zip_archive_file_stat mainStat={0};
    BOOL bounded=mainIndex>=0 && mz_zip_reader_file_stat(&zip,mainIndex,&mainStat) && mainStat.m_uncomp_size<=256*1024*1024;
    size_t mainSize=0;void *mainBytes=bounded?mz_zip_reader_extract_to_heap(&zip,mainIndex,&mainSize,0):NULL;
    NSData *main=mainBytes?[NSData dataWithBytesNoCopy:mainBytes length:mainSize freeWhenDone:YES]:nil;
    NSString *sealName=[root stringByAppendingPathComponent:@"_CodeSignature/CodeResources"];
    int sealIndex=root?mz_zip_reader_locate_file(&zip,sealName.UTF8String,NULL,MZ_ZIP_FLAG_CASE_SENSITIVE):-1;
    if(sealIndex<0 && root)sealIndex=mz_zip_reader_locate_file(&zip,[root stringByAppendingPathComponent:@"CodeResources"].UTF8String,NULL,MZ_ZIP_FLAG_CASE_SENSITIVE);
    size_t resourceSize=0;void *resourceBytes=sealIndex<0?NULL:mz_zip_reader_extract_to_heap(&zip,sealIndex,&resourceSize,0);
    NSData *oldResources=resourceBytes?[NSData dataWithBytesNoCopy:resourceBytes length:resourceSize freeWhenDone:YES]:nil;
    if(main && !IPAMachOResourceRequired(main,oldResources,sealIndex>=0)){mz_zip_reader_end(&zip);return source;}
    if(!root || !main || mainSize>256*1024*1024 || !S_ISREG((mainStat.m_external_attr>>16)&S_IFMT)){
        mz_zip_reader_end(&zip);*error=Failure(@"无法读取普通文件格式的应用可执行文件");return nil;
    }
    NSMutableDictionary *files=[NSMutableDictionary dictionary];BOOL ok=YES;NSString *prefix=[root stringByAppendingString:@"/"];
    NSString *resourceRulesPath=[root stringByAppendingPathComponent:@"ResourceRules.plist"];
    int resourceRulesIndex=mz_zip_reader_locate_file(&zip,resourceRulesPath.UTF8String,NULL,MZ_ZIP_FLAG_CASE_SENSITIVE);
    id suppliedRules=nil;
    if(resourceRulesIndex>=0) {
        size_t ruleSize=0;void *ruleBytes=mz_zip_reader_extract_to_heap(&zip,resourceRulesIndex,&ruleSize,0);
        NSData *ruleData=ruleBytes?[NSData dataWithBytesNoCopy:ruleBytes length:ruleSize freeWhenDone:YES]:nil;
        id ruleObject=ruleData?[NSPropertyListSerialization propertyListWithData:ruleData options:NSPropertyListImmutable format:nil error:nil]:nil;
        if([ruleObject isKindOfClass:NSDictionary.class] && [ruleObject[@"rules"] isKindOfClass:NSDictionary.class]) suppliedRules=ruleObject[@"rules"];
    }
    NSDictionary *rules=suppliedRules ?: @{@".*":@YES,@"Info.plist":@{@"omit":@YES,@"weight":@10},
        @"ResourceRules.plist":@{@"omit":@YES,@"weight":@100},
        @"^SC_Info/.*\\.sinf$":@{@"omit":@YES,@"weight":@10000},
        @"^SC_Info/.*\\.supp$":@{@"omit":@YES,@"weight":@10000}};
    for(uint32_t i=0;i<count && ok;i++) {
        mz_zip_archive_file_stat s;if(canceled() || !mz_zip_reader_file_stat(&zip,i,&s)){ok=NO;break;}
        NSString *name=IPAEntryName(&zip,i);if(!name){ok=NO;break;}if(s.m_is_directory || ![name hasPrefix:prefix] || [name isEqual:executable])continue;
        NSString *relative=[name substringFromIndex:prefix.length];if([relative hasPrefix:@"_CodeSignature/"] || [relative isEqual:info[@"CFBundleExecutable"]])continue;
        NSString *winner=nil;double weight=-DBL_MAX;id decision=nil;
        for(NSString *pattern in rules) {
            NSRegularExpression *regex=[NSRegularExpression regularExpressionWithPattern:pattern options:0 error:nil];
            if(!regex || ![regex firstMatchInString:relative options:0 range:NSMakeRange(0,relative.length)])continue;
            id rule=rules[pattern];double candidate=[rule isKindOfClass:NSDictionary.class]?[rule[@"weight"] doubleValue]:0;
            if(!winner || candidate>weight){winner=pattern;weight=candidate;decision=rule;}
        }
        if(!winner || ([decision isKindOfClass:NSNumber.class] && ![decision boolValue]) ||
            ([decision isKindOfClass:NSDictionary.class] && [decision[@"omit"] boolValue]))continue;
        if(((s.m_external_attr>>16)&S_IFMT)==S_IFLNK){*error=Failure(@"缺失资源签名的 IPA 包含符号链接，暂不能安全重建签名");ok=NO;break;}
        IPAResourceHash hash;CC_SHA1_Init(&hash.hash);
        if(!mz_zip_reader_extract_to_callback(&zip,i,IPAHashWrite,&hash,0)){ok=NO;break;}
        unsigned char digest[20];CC_SHA1_Final(digest,&hash.hash);files[relative]=[NSData dataWithBytes:digest length:20];
    }
    NSDictionary *manifest=@{@"files":files,@"rules":rules};
    NSData *resources=ok?[NSPropertyListSerialization dataWithPropertyList:manifest format:NSPropertyListXMLFormat_v1_0 options:0 error:error]:nil;
    size_t infoSize=0;void *ib=ok?mz_zip_reader_extract_to_heap(&zip,infoIndex,&infoSize,0):NULL;
    NSData *infoData=ib?[NSData dataWithBytesNoCopy:ib length:infoSize freeWhenDone:YES]:nil;
    NSData *signedMain=resources && infoData?IPASignMachO(main,info[@"CFBundleIdentifier"],infoData,resources,error):nil;
    ok=ok && signedMain && mz_zip_writer_init_file(&writer,destination.fileSystemRepresentation,0);
    for(uint32_t i=0;i<count && ok;i++) {
        mz_zip_archive_file_stat s;if(canceled() || !mz_zip_reader_file_stat(&zip,i,&s)){ok=NO;break;}
        NSString *name=IPAEntryName(&zip,i);if(!name){ok=NO;break;}if([name isEqual:executable] || [name hasPrefix:[prefix stringByAppendingString:@"_CodeSignature/"]])continue;
        ok=mz_zip_writer_add_from_zip_reader(&writer,&zip,i);
    }
    if(ok)ok=mz_zip_writer_add_mem(&writer,executable.UTF8String,signedMain.bytes,signedMain.length,0) &&
        mz_zip_writer_add_mem(&writer,sealName.UTF8String,resources.bytes,resources.length,0) && mz_zip_writer_finalize_archive(&writer);
    uint64_t central=writer.m_central_directory_file_ofs;
    if(writer.m_pState)mz_zip_writer_end(&writer);mz_zip_reader_end(&zip);
    if(ok)ok=IPAExecutableAttributes(destination,central,executable,mainStat.m_external_attr);
    if(!ok){[NSFileManager.defaultManager removeItemAtURL:destination error:nil];if(!*error)*error=Failure(canceled()?@"已取消准备安装副本":@"无法重建安装副本资源签名");return nil;}
    fprintf(stderr,"[GUEST-IPA-SIGN] resource-manifest-restored=1 files=%lu original-preserved=1 ad-hoc=1\n",(unsigned long)files.count);
    return destination;
}
