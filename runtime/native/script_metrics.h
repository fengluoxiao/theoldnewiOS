/* This Source Code Form is subject to the Mozilla Public License, v. 2.0. */
// A bounded per-application local journal. No Apple telemetry endpoint or
// successful remote delivery is invented by the compatibility provider.
static void flushScriptMetrics(ONApplicationScript *state) {
    if(!state.metrics.count)return;
    NSString *scope=state.configuration[@"storageNamespace"];if(!scope)return;
    NSURL *root=[NSFileManager.defaultManager URLsForDirectory:NSApplicationSupportDirectory inDomains:NSUserDomainMask].firstObject;
    root=[root URLByAppendingPathComponent:@"OldNewiOSScriptEvents" isDirectory:YES];
    NSError *error=nil;
    if(![NSFileManager.defaultManager createDirectoryAtURL:root withIntermediateDirectories:YES attributes:nil error:&error]){NSLog(@"[SCRIPT-METRICS] local journal directory failed: %@",error);return;}
    NSString *name=[scope stringByAddingPercentEncodingWithAllowedCharacters:NSCharacterSet.alphanumericCharacterSet];
    NSURL *file=[root URLByAppendingPathComponent:[name stringByAppendingString:@".jsonl"]];
    NSNumber *size=nil;[file getResourceValue:&size forKey:NSURLFileSizeKey error:NULL];
    if(size.unsignedLongLongValue>2*1024*1024) {
        NSURL *previous=[root URLByAppendingPathComponent:[name stringByAppendingString:@".previous.jsonl"]];
        [NSFileManager.defaultManager removeItemAtURL:previous error:NULL];
        if(![NSFileManager.defaultManager moveItemAtURL:file toURL:previous error:&error]){NSLog(@"[SCRIPT-METRICS] local journal rotation failed: %@",error);return;}
    }
    if(![NSFileManager.defaultManager fileExistsAtPath:file.path]&&![NSFileManager.defaultManager createFileAtPath:file.path contents:nil attributes:nil])return;
    NSFileHandle *handle=[NSFileHandle fileHandleForWritingToURL:file error:&error];
    if(!handle){NSLog(@"[SCRIPT-METRICS] local journal open failed: %@",error);return;}
    @try {
        [handle seekToEndOfFile];for(NSData *entry in state.metrics)[handle writeData:entry];
        [handle synchronizeFile];[state.metrics removeAllObjects];
        NSLog(@"[SCRIPT-METRICS] flushed local event journal; no remote delivery");
    }@catch(NSException *exception){NSLog(@"[SCRIPT-METRICS] local journal write failed: %@",exception.reason);}
    @finally{[handle closeFile];}
}
static void recordScriptMetric(ONApplicationScript *state,JSValue *channel,JSValue *event) {
    NSDictionary *record=@{@"channel":channel.toObject?:NSNull.null,@"event":event.toObject?:NSNull.null,@"timestamp":@(NSDate.date.timeIntervalSince1970)};
    if(![NSJSONSerialization isValidJSONObject:record]){NSLog(@"[SCRIPT-METRICS] event is not JSON serializable");return;}
    NSData *data=[NSJSONSerialization dataWithJSONObject:record options:0 error:NULL];
    if(!data||data.length>64*1024)return;
    if(state.metrics.count>=256)flushScriptMetrics(state);
    if(state.metrics.count>=256){NSLog(@"[SCRIPT-METRICS] local journal unavailable; buffer full");return;}
    NSMutableData *line=[data mutableCopy];[line appendBytes:"\n" length:1];[state.metrics addObject:line];
}
