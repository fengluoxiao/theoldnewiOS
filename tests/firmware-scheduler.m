// Actual production admission helper; fake scheduler only models failures.
#import <Foundation/Foundation.h>
#import <dispatch/dispatch.h>
#include <stdio.h>
#include <assert.h>
@interface BGTask : NSObject @end
@implementation BGTask @end
@interface BGTaskRequest : NSObject
@property(nonatomic) NSString *identifier;
@end
@implementation BGTaskRequest @end
#import "../firmware/ios/IPSWTaskScheduler.inc"
@interface SchedulerFixture : NSObject <IPSWScheduling>
@property(nonatomic) NSMutableSet *registered;
@property(nonatomic) BOOL refuse;
@property(nonatomic) BOOL throwSubmit;
@property(nonatomic) unsigned submits;
@end
@implementation SchedulerFixture
- (instancetype)init { if((self=[super init])) _registered=[NSMutableSet set];return self; }
- (BOOL)registerForTaskWithIdentifier:(NSString *)identifier usingQueue:(dispatch_queue_t)queue launchHandler:(void (^)(BGTask *))handler {
    if(self.refuse)return NO;[self.registered addObject:identifier];return YES;
}
- (BOOL)submitTaskRequest:(BGTaskRequest *)request error:(NSError **)error {
    self.submits++;
    if(self.throwSubmit || ![self.registered containsObject:request.identifier])
        [NSException raise:NSInternalInconsistencyException format:@"No launch handler registered for %@",request.identifier];
    return YES;
}
@end
int main(void) { @autoreleasepool {
    SchedulerFixture *s=[SchedulerFixture new];BGTaskRequest *r=[BGTaskRequest new];NSError *error=nil;
    [s registerForTaskWithIdentifier:@"prefix.*" usingQueue:nil launchHandler:nil];r.identifier=@"prefix.UUID";
    BOOL reproduced=NO;@try{[s submitTaskRequest:r error:&error];}@catch(NSException *e){reproduced=YES;}assert(reproduced);
    s=[SchedulerFixture new];r.identifier=IPSWContinuedID;
    BOOL registered=IPSWRegister(s,IPSWContinuedID,^(BGTask *t){});assert(registered);
    assert(IPSWSubmit(s,r,IPSWContinuedID,registered,&error) && s.submits==1);
    r.identifier=@"unexpected.UUID";assert(!IPSWSubmit(s,r,IPSWContinuedID,YES,&error) && s.submits==1);
    s.refuse=YES;r.identifier=IPSWProcessingID;registered=IPSWRegister(s,IPSWProcessingID,^(BGTask *t){});
    assert(!registered && !IPSWSubmit(s,r,IPSWProcessingID,registered,&error) && s.submits==1);
    s.throwSubmit=YES;r.identifier=IPSWContinuedID;
    assert(!IPSWSubmit(s,r,IPSWContinuedID,YES,&error) && error);
    puts("Offline background admission passes: wildcard mismatch reproduced, exact registration, refusal/mismatch gate and framework exception containment. Not iOS scheduler execution.");
}return 0; }
