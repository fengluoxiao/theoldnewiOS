// GPL-2.0-or-later. Read bounded metadata; send the original archive to the guest.
#import <errno.h>
#import <sys/stat.h>
static NSError *GuestIPAArchiveError(NSString *stage, NSString *reason, NSInteger code, NSError *underlying, uint64_t size) {
    NSMutableDictionary *details=[@{NSLocalizedDescriptionKey:[NSString stringWithFormat:@"%@：%@\n大小：%@\n错误码：%ld",stage,reason,
        [NSByteCountFormatter stringFromByteCount:size countStyle:NSByteCountFormatterCountStyleFile],(long)code],@"stage":stage,@"bytes":@(size)} mutableCopy];
    if(underlying)details[NSUnderlyingErrorKey]=underlying;
    return [NSError errorWithDomain:@"OldNewFirmware.IPA" code:code userInfo:details];
}
static NSDictionary *GuestIPAMetadata(NSURL *url, NSString *guestVersion, NSError **error) {
    mz_zip_archive zip={0}; NSDictionary *info=nil; NSString *infoPath=nil;
    errno=0;FILE *file=fopen(url.fileSystemRepresentation,"rb");
    int saved=errno;struct stat attributes={0};
    if(!file) {
        NSError *cause=[NSError errorWithDomain:NSPOSIXErrorDomain code:saved userInfo:nil];
        *error=GuestIPAArchiveError(@"打开 IPA",cause.localizedDescription,saved,cause,0);return nil;
    }
    if(fstat(fileno(file),&attributes) || !S_ISREG(attributes.st_mode)) {
        saved=errno?:EINVAL;fclose(file);
        NSError *cause=[NSError errorWithDomain:NSPOSIXErrorDomain code:saved userInfo:nil];
        *error=GuestIPAArchiveError(@"读取 IPA 文件属性",cause.localizedDescription,saved,cause,0);return nil;
    }
    uint64_t bytes=attributes.st_size;
    unsigned char prefix[16]={0};size_t prefixSize=fread(prefix,1,sizeof(prefix),file);rewind(file);
    NSMutableString *signature=[NSMutableString string];for(size_t i=0;i<prefixSize;i++)[signature appendFormat:@"%02x",prefix[i]];
    fprintf(stderr,"[GUEST-IPA-ARCHIVE] file=%s bytes=%llu header=%s\n",url.lastPathComponent.UTF8String,(unsigned long long)bytes,signature.UTF8String);
    if (!mz_zip_reader_init_cfile(&zip,file,bytes,0)) {
        mz_zip_error status=mz_zip_get_last_error(&zip);
        NSString *native=[NSString stringWithUTF8String:mz_zip_get_error_string(status)] ?: @"unknown ZIP error";
        NSString *reason=status==MZ_ZIP_FAILED_FINDING_CENTRAL_DIR ? @"找不到 ZIP 压缩目录；文件可能未下载完整或已截断" :
            status==MZ_ZIP_NOT_AN_ARCHIVE ? @"文件不是完整的 ZIP/IPA 压缩包" : native;
        reason=[NSString stringWithFormat:@"%@\nminiz：%@",reason,native];
        fprintf(stderr,"[GUEST-IPA-ARCHIVE] init-failed zip-error=%d reason=%s\n",status,native.UTF8String);
        fclose(file);*error=GuestIPAArchiveError(@"解析 IPA 压缩目录",reason,status,nil,bytes);return nil;
    }
    mz_uint count=mz_zip_reader_get_num_files(&zip); BOOL valid=count>0 && count<=50000;
    NSMutableSet *seen=[NSMutableSet set];
    for(mz_uint i=0;valid && i<count;i++) {
        mz_zip_archive_file_stat st; char name[1025];
        mz_uint length=mz_zip_reader_get_filename(&zip,i,name,sizeof(name));
        if(!length || length>sizeof(name) || !onios_zip_path_valid(name,length-1) ||
            !mz_zip_reader_file_stat(&zip,i,&st) || st.m_is_encrypted || !st.m_is_supported) { valid=NO;break; }
        NSString *path=[[NSString alloc] initWithBytes:name length:length-1 encoding:NSUTF8StringEncoding];
        NSString *key=path.precomposedStringWithCanonicalMapping.lowercaseString;
        if(!path || [seen containsObject:key]) { valid=NO;break; } [seen addObject:key];
        NSArray *parts=path.pathComponents;
        if(parts.count==3 && [parts[0] isEqual:@"Payload"] && [parts[1] hasSuffix:@".app"] && [parts[2] isEqual:@"Info.plist"]) {
            if(infoPath || st.m_uncomp_size>4*1024*1024) { valid=NO;break; }
            infoPath=path; size_t size=0; void *bytes=mz_zip_reader_extract_to_heap(&zip,i,&size,0);
            if(bytes) {
                id object=[NSPropertyListSerialization propertyListWithData:[NSData dataWithBytes:bytes length:size]
                    options:NSPropertyListImmutable format:nil error:nil];
                if([object isKindOfClass:NSDictionary.class]) info=object;
                mz_free(bytes);
            }
        }
    }
    NSString *executable=[info[@"CFBundleExecutable"] isKindOfClass:NSString.class] ? info[@"CFBundleExecutable"] : nil;
    NSString *bundle=[info[@"CFBundleIdentifier"] isKindOfClass:NSString.class] ? info[@"CFBundleIdentifier"] : nil;
    if(valid && executable.length && bundle.length && [executable isEqual:executable.lastPathComponent] &&
        ![executable isEqual:@".."] && ![executable isEqual:@"."]) {
        NSString *path=[infoPath.stringByDeletingLastPathComponent stringByAppendingPathComponent:executable];
        valid=mz_zip_reader_locate_file(&zip,path.UTF8String,NULL,MZ_ZIP_FLAG_CASE_SENSITIVE)>=0;
    } else valid=NO;
    mz_zip_error zipError=mz_zip_get_last_error(&zip);
    mz_zip_reader_end(&zip);fclose(file);
    if(!valid) {
        NSString *native=[NSString stringWithUTF8String:mz_zip_get_error_string(zipError)] ?: @"unknown";
        *error=GuestIPAArchiveError(@"检查 IPA 内容",[NSString stringWithFormat:@"Payload、Info.plist 或可执行文件无效\nZIP：%@",native],1000+zipError,nil,bytes);return nil;
    }
    NSString *minimum=[info[@"MinimumOSVersion"] isKindOfClass:NSString.class] ? info[@"MinimumOSVersion"] : nil;
    if(minimum && guestVersion && [minimum compare:guestVersion options:NSNumericSearch]==NSOrderedDescending) {
        *error=Failure([NSString stringWithFormat:@"此应用需要 iOS %@，当前客体为 %@",minimum,guestVersion]);return nil;
    }
    return info;
}
