// GPL-2.0-or-later. Exact registration, never submit an unregistered request.
@class BGTask, BGTaskRequest;
static NSString * const IPSWProcessingID = @"com.fengluoxiao.oldnewios.firmware.ipsw-processing";
static NSString * const IPSWContinuedID = @"com.fengluoxiao.oldnewios.firmware.ipsw-continued";
@protocol IPSWScheduling <NSObject>
- (BOOL)registerForTaskWithIdentifier:(NSString *)identifier usingQueue:(dispatch_queue_t)queue launchHandler:(void (^)(BGTask *))handler;
- (BOOL)submitTaskRequest:(BGTaskRequest *)request error:(NSError **)error;
@end
static BOOL IPSWRegister(id<IPSWScheduling> scheduler, NSString *identifier, void (^handler)(BGTask *)) {
    @try { return [scheduler registerForTaskWithIdentifier:identifier usingQueue:dispatch_get_main_queue() launchHandler:handler]; }
    @catch (NSException *exception) {
        fprintf(stderr,"[IPSW-BACKGROUND] register-exception=%s identifier=%s\n",exception.reason.UTF8String,identifier.UTF8String);
        return NO;
    }
}
static BOOL IPSWSubmit(id<IPSWScheduling> scheduler, BGTaskRequest *request, NSString *identifier, BOOL registered, NSError **error) {
    if (!registered || ![[request valueForKey:@"identifier"] isEqual:identifier]) {
        if (error) *error = [NSError errorWithDomain:@"IPSWBackground" code:1 userInfo:
            @{NSLocalizedDescriptionKey:@"系统未接受后台任务注册；文件保留，返回应用后可继续处理。"}];
        return NO;
    }
    @try { return [scheduler submitTaskRequest:request error:error]; }
    @catch (NSException *exception) {
        fprintf(stderr,"[IPSW-BACKGROUND] submit-exception=%s identifier=%s\n",exception.reason.UTF8String,identifier.UTF8String);
        if (error) *error = [NSError errorWithDomain:@"IPSWBackground" code:2 userInfo:
            @{NSLocalizedDescriptionKey:exception.reason ?: @"后台任务不可用"}];
        return NO;
    }
}
