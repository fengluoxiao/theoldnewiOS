#pragma once

#import "../firmware/ios/HostRuntimeStatus.h"

static inline BOOL ONFHostRuntimeStatusFixture(void) {
    NSString *noSpace = [NSString stringWithFormat:@"JIT: vm_remap: %s",
        mach_error_string(KERN_NO_SPACE)];
    if (!ONFIDroidmonyJITNoSpace(noSpace) ||
        ONFIDroidmonyJITNoSpace(@"no debugger is there") ||
        ONFIDroidmonyJITNoSpace(@"JIT: vm_remap: protection failure") ||
        ![ONFIDroidmonyJITFailureDetail(noSpace, (size_t)512 << 20) containsString:@"512 MiB"] ||
        ![ONFIDroidmonyJITFailureDetail(@"no debugger is there", (size_t)512 << 20)
            containsString:@"no debugger is there"] ||
        ONFIDroidmonyRunExitDetail(0).length == 0 ||
        ![ONFIDroidmonyRunExitDetail(1) containsString:@"status=1"] ||
        ![ONFIDroidmonyRunExitDetail(1) containsString:@"重启"] ||
        ![ONFIDroidmonyRunExitDetail(2) containsString:@"status=2"] ||
        ![ONFHostRuntimeStopDetail(@0) containsString:@"已结束"] ||
        ![ONFHostRuntimeStopDetail(@1) containsString:@"1"] ||
        ![ONFHostRuntimeStopDetail(nil) containsString:@"未报告"]) return NO;

    if (![ONFIDroidmonyExecutionDetail(NO, NO, NO, NO) containsString:@"尚未准备"] ||
        ![ONFIDroidmonyExecutionDetail(YES, YES, YES, YES) containsString:@"当前暂停"] ||
        ![ONFIDroidmonyExecutionDetail(YES, NO, NO, NO) containsString:@"尚未收到"] ||
        ![ONFIDroidmonyExecutionDetail(YES, NO, YES, NO) containsString:@"当前面板未就绪"] ||
        ![ONFIDroidmonyExecutionDetail(YES, NO, YES, YES) containsString:@"桌面就绪需另行确认"]) return NO;
    return YES;
}
