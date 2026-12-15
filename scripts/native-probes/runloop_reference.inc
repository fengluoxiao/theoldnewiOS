// Independent native CF behavior, executed inside the iOS27 fixture. This
// does not load guest UIKit or establish an original application/UI pass.
static NSMutableArray<NSString *> *ONLoopEvents;
static unsigned ONLoopRetains,ONLoopReleases,ONLoopTimers;
static const void *ONLoopRetain(const void *info) { ONLoopRetains++;return (char *)info+4; }
static void ONLoopRelease(const void *info) { if(info==(void *)0x104)ONLoopReleases++; }
static void ONLoopSource(void *info) { [ONLoopEvents addObject:@"source"]; }
static void ONLoopTimer(CFRunLoopTimerRef timer,void *info) {
    if(info!=(void *)0x104)abort();ONLoopTimers++;
}
static NSDictionary *ONRunLoopReference(void) {
    ONLoopEvents=[NSMutableArray new];ONLoopRetains=ONLoopReleases=ONLoopTimers=0;
    CFRunLoopRef loop=CFRunLoopGetCurrent();CFStringRef mode=CFSTR("ONReferenceMode");
    CFRunLoopSourceContext sourceContext={.version=0,.perform=ONLoopSource};
    CFRunLoopSourceRef source=CFRunLoopSourceCreate(NULL,0,&sourceContext);
    CFRunLoopAddSource(loop,source,mode);
    CFRunLoopObserverRef first=CFRunLoopObserverCreateWithHandler(NULL,kCFRunLoopBeforeSources,true,-10,
        ^(CFRunLoopObserverRef observer,CFRunLoopActivity activity){
            CFStringRef current=CFRunLoopCopyCurrentMode(loop);
            if(!current||!CFEqual(current,mode))abort();CFRelease(current);
            [ONLoopEvents addObject:@"first"];
        });
    CFRunLoopObserverRef once=CFRunLoopObserverCreateWithHandler(NULL,kCFRunLoopBeforeSources,false,10,
        ^(CFRunLoopObserverRef observer,CFRunLoopActivity activity){[ONLoopEvents addObject:@"once"];});
    CFRunLoopAddObserver(loop,first,mode);CFRunLoopAddObserver(loop,once,mode);
    CFRunLoopSourceSignal(source);
    SInt32 sourceResult=CFRunLoopRunInMode(mode,0,true);
    NSArray *order=[ONLoopEvents copy];
    BOOL orderOK=[order isEqual:@[@"first",@"once",@"source"]];
    BOOL onceInvalid=!CFRunLoopObserverIsValid(once);
    CFRunLoopTimerContext timerContext={.version=0,.info=(void *)0x100,
        .retain=ONLoopRetain,.release=ONLoopRelease};
    CFRunLoopTimerRef timer=CFRunLoopTimerCreate(NULL,CFAbsoluteTimeGetCurrent()-1,0,0,0,ONLoopTimer,&timerContext);
    CFRunLoopAddTimer(loop,timer,mode);
    // A zero-time poll may return before the native timer-port message is
    // delivered, even when its deadline is already past. Give it a bounded
    // interval; preserve counts to distinguish dispatch from ownership.
    CFRunLoopRunInMode(mode,0.03,false);
    BOOL timerInvalid=!CFRunLoopTimerIsValid(timer);
    unsigned releasesBeforeCFRelease=ONLoopReleases;
    CFRelease(timer);
    BOOL timerOK=ONLoopTimers==1&&ONLoopRetains==1&&ONLoopReleases==1&&timerInvalid;
    CFRunLoopObserverInvalidate(first);CFRelease(first);CFRelease(once);
    CFRunLoopSourceInvalidate(source);CFRelease(source);
    NSDictionary *result=@{@"evidence":@"Native iOS27 public CF callbacks only",
        @"source_result":@(sourceResult),@"ordered_callbacks":order,@"order_passed":@(orderOK),
        @"oneshot_invalidated":@(onceInvalid),@"timer_context_passed":@(timerOK),
        @"timer_calls":@(ONLoopTimers),@"context_retains":@(ONLoopRetains),
        @"context_releases_before_final_release":@(releasesBeforeCFRelease),@"context_releases":@(ONLoopReleases),
        @"passed":@(orderOK&&onceInvalid&&timerOK&&sourceResult==kCFRunLoopRunHandledSource)};
    ONLoopEvents=nil;return result;
}
