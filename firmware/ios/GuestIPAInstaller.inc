// GPL-2.0-or-later. Serial, bounded guest RPC; no guest files edited behind its FS.
#import "GuestIPAArchive.inc"
@interface GuestIPAInstaller : NSObject
@property(atomic) BOOL canceled;
@property(nonatomic) BOOL busy;
@property(nonatomic,copy) void (^progress)(NSString *,double);
@property(nonatomic,copy) void (^completion)(NSError *);
- (void)installURL:(NSURL *)url guestVersion:(NSString *)version;
@end
@implementation GuestIPAInstaller
- (void)report:(NSString *)message fraction:(double)fraction {
    dispatch_async(dispatch_get_main_queue(),^{ if(self.progress) self.progress(message,fraction); });
}
- (NSData *)rpc:(NSString *)command body:(NSData *)body timeout:(NSTimeInterval)timeout error:(NSError **)error {
    if(self.canceled || !qemu_ios_ui_ready()) { *error=Failure(@"安装已停止");return nil; }
    NSString *identifier=[@"onios-" stringByAppendingString:NSUUID.UUID.UUIDString];
    NSString *request=[NSString stringWithFormat:@"%@ %@\n%@",identifier,command,[(body ?: NSData.data) base64EncodedStringWithOptions:0]];
    if(!qemu_ios_agent_request(request.UTF8String)) { *error=Failure(@"客体安装通道尚未就绪，请在系统桌面出现后再试");return nil; }
    double active=0,previous=CACurrentMediaTime();
    while(!self.canceled && qemu_ios_ui_ready() && active<timeout) {
        char *raw=qemu_ios_agent_result();
        if(raw) {
            NSString *reply=[[NSString alloc] initWithUTF8String:raw];qemu_ios_agent_free_result(raw);
            NSRange line=[reply rangeOfString:@"\n"];
            if(reply && line.location!=NSNotFound) {
                NSString *header=[reply substringToIndex:line.location];
                NSString *prefix=[identifier stringByAppendingString:@" "];
                if([header hasPrefix:prefix]) {
                    NSString *code=[header substringFromIndex:prefix.length];long long status;
                    NSScanner *scan=[NSScanner scannerWithString:code];
                    NSData *data=[[NSData alloc] initWithBase64EncodedString:[reply substringFromIndex:line.location+1] options:0];
                    if(![scan scanLongLong:&status] || !scan.isAtEnd || !data) *error=Failure(@"客体返回了无效的安装响应");
                    else if(status) *error=Failure([NSString stringWithFormat:@"客体安装请求失败（%lld）：%@",status,
                        [[NSString alloc] initWithData:data encoding:NSUTF8StringEncoding] ?: @""]);
                    else return data;
                    return nil;
                }
            }
        }
        usleep(50000);
        double now=CACurrentMediaTime(); if(!qemu_ios_ui_paused()) active+=now-previous; previous=now;
    }
    qemu_ios_agent_cancel(identifier.UTF8String);
    *error=Failure(self.canceled ? @"已取消安装" : @"等待客体安装服务超时或系统已停止");return nil;
}
- (BOOL)upload:(NSURL *)file path:(NSString *)path chunked:(BOOL)chunked report:(BOOL)report error:(NSError **)error {
    uint64_t total=[[NSFileManager.defaultManager attributesOfItemAtPath:file.path error:error] fileSize];
    if(*error) return NO;
    if(total>192*1024 && !chunked) { *error=Failure(@"客体助手不支持分块传输，无法安装此 IPA");return NO; }
    NSFileHandle *handle=[NSFileHandle fileHandleForReadingFromURL:file error:error];if(!handle)return NO;
    uint64_t offset=0;BOOL ok=YES;
    do {
        NSData *data=[handle readDataUpToLength:chunked ? 128*1024 : 192*1024 error:error];
        if(!data || (!data.length && offset<total)) { if(!*error)*error=Failure(@"读取待安装文件失败");ok=NO;break; }
        BOOL final=offset+data.length==total;
        NSString *command=chunked ? [NSString stringWithFormat:@"putpart %llu %d 755 %@",(unsigned long long)offset,final,path] :
            [NSString stringWithFormat:@"put %@ 755",path];
        if(![self rpc:command body:data timeout:180 error:error]) { ok=NO;break; }
        offset+=data.length;
        if(report) [self report:IPSWByteProgress(@"传入客体",offset,total) fraction:total ? (double)offset/total : 1];
    } while(offset<total);
    [handle closeAndReturnError:nil];return ok;
}
- (void)installURL:(NSURL *)url guestVersion:(NSString *)version {
    if(self.busy)return;self.busy=YES;self.canceled=NO;
    [self report:@"正在读取 IPA…" fraction:0];
    dispatch_async(dispatch_get_global_queue(QOS_CLASS_UTILITY,0),^{
        NSString *token=NSUUID.UUID.UUIDString;
        NSURL *directory=[[DiagnosticDocuments() URLByAppendingPathComponent:@"ImportedIPAs" isDirectory:YES]
            URLByAppendingPathComponent:token isDirectory:YES];
        NSError *error=nil;
        [NSFileManager.defaultManager createDirectoryAtURL:directory withIntermediateDirectories:YES attributes:nil error:&error];
        NSURL *local=[directory URLByAppendingPathComponent:@"Source.ipa"];
        BOOL access=[url startAccessingSecurityScopedResource];__block NSError *copyError=nil;
        if(!error) [[NSFileCoordinator new] coordinateReadingItemAtURL:url options:0 error:&error byAccessor:^(NSURL *readable){
            __block double last=0;
            CopyIPSWFile(readable,local,^BOOL{return self.canceled;},^(uint64_t done,uint64_t total){
                double now=CACurrentMediaTime();if(now-last<.2 && done!=total)return;last=now;
                [self report:IPSWByteProgress(@"导入 IPA",done,total) fraction:total?(double)done/total:0];
            },&copyError);
        }];
        if(access)[url stopAccessingSecurityScopedResource];error=error?:copyError;
        NSDictionary *metadata=error?nil:GuestIPAMetadata(local,version,&error);
        NSString *remote=[@"/var/tmp/onios-install-" stringByAppendingString:token];
        NSString *archive=[remote stringByAppendingString:@".ipa"];
        BOOL wroteGuest=NO;
        if(!error && metadata) {
            [self report:@"正在连接客体安装服务…" fraction:0];
            NSData *hello=[self rpc:@"ping" body:nil timeout:60 error:&error];
            NSString *text=hello?[[NSString alloc] initWithData:hello encoding:NSUTF8StringEncoding]:nil;
            NSArray *ops=[text componentsSeparatedByCharactersInSet:NSCharacterSet.whitespaceAndNewlineCharacterSet];
            BOOL chunked=[ops containsObject:@"putpart"];
            if(!error && ![ops containsObject:@"spawn"])error=Failure(@"客体助手缺少安装所需的 spawn 服务");
            NSURL *resource=[NSBundle.mainBundle URLForResource:@"GuestInstaller-armv6.bin" withExtension:@"zlib"];
            NSURL *helper=[directory URLByAppendingPathComponent:@"Installer.bin"];
            if(!error) {
                NSData *packed=[NSData dataWithContentsOfURL:resource];
                NSMutableData *bytes=[NSMutableData dataWithLength:512*1024];uLongf length=bytes.length;
                if(!packed || uncompress(bytes.mutableBytes,&length,packed.bytes,packed.length)!=Z_OK)
                    error=Failure(@"安装辅助程序缺失或损坏");
                else { bytes.length=length;[bytes writeToURL:helper options:NSDataWritingAtomic error:&error]; }
            }
            if(!error) { wroteGuest=YES;[self upload:helper path:remote chunked:chunked report:NO error:&error]; }
            if(!error) [self upload:local path:archive chunked:chunked report:YES error:&error];
            if(!error) {
                [self report:@"传输完成，客体系统正在安装…" fraction:1];
                NSMutableData *args=[NSMutableData data];
                for(NSString *argument in @[remote,archive]) { [args appendData:[argument dataUsingEncoding:NSUTF8StringEncoding]];uint8_t zero=0;[args appendBytes:&zero length:1]; }
                [self rpc:@"spawn" body:args timeout:240 error:&error];
            }
        }
        // Only generated guest temporary paths; installed application data is owned by installd.
        if(wroteGuest && qemu_ios_ui_ready() && !qemu_ios_ui_paused()) {
            BOOL canceled=self.canceled;self.canceled=NO;
            for(NSString *path in @[archive,[archive stringByAppendingString:@".it-agent-part"],remote]) {
                NSError *ignored=nil;[self rpc:[@"unlink " stringByAppendingString:path] body:nil timeout:5 error:&ignored];
            }
            self.canceled=canceled;
        }
        fprintf(stderr,"[GUEST-IPA-INSTALL] bundle=%s result=%s\n",[metadata[@"CFBundleIdentifier"] UTF8String]?:"unknown",error.description.UTF8String?:"success");
        dispatch_async(dispatch_get_main_queue(),^{self.busy=NO;if(self.completion)self.completion(error);});
    });
}
@end
