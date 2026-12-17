// GPL-2.0-or-later. Read bounded metadata; send the original archive to the guest.
static NSDictionary *GuestIPAMetadata(NSURL *url, NSString *guestVersion, NSError **error) {
    mz_zip_archive zip={0}; NSDictionary *info=nil; NSString *infoPath=nil;
    if (!mz_zip_reader_init_file(&zip,url.fileSystemRepresentation,0)) { *error=Failure(@"无法读取 IPA");return nil; }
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
    mz_zip_reader_end(&zip);
    if(!valid) { *error=Failure(@"IPA 的 Payload、应用信息或可执行文件无效");return nil; }
    NSString *minimum=[info[@"MinimumOSVersion"] isKindOfClass:NSString.class] ? info[@"MinimumOSVersion"] : nil;
    if(minimum && guestVersion && [minimum compare:guestVersion options:NSNumericSearch]==NSOrderedDescending) {
        *error=Failure([NSString stringWithFormat:@"此应用需要 iOS %@，当前客体为 %@",minimum,guestVersion]);return nil;
    }
    return info;
}
