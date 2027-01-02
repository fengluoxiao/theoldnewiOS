#pragma once

#import "../firmware/ios/HostRuntimeStatus.h"

static inline BOOL ONFHostRuntimeStatusFixture(void) {
    NSString *noSpace = [NSString stringWithFormat:@"JIT: vm_remap: %s",
        mach_error_string(KERN_NO_SPACE)];
    if (!ONFIDroidmonyJITNoSpace(noSpace) ||
        ONFIDroidmonyJITNoSpace(@"no debugger is there") ||
        ONFIDroidmonyJITNoSpace(@"JIT: vm_remap: protection failure") ||
        ONFIDroidmonyJITRetryCacheBytes(noSpace, (size_t)512 << 20) != ((size_t)256 << 20) ||
        ONFIDroidmonyJITRetryCacheBytes(noSpace, (size_t)256 << 20) != ((size_t)128 << 20) ||
        ONFIDroidmonyJITRetryCacheBytes(noSpace, (size_t)128 << 20) != 0 ||
        ONFIDroidmonyJITRetryCacheBytes(@"no debugger is there", (size_t)512 << 20) != 0 ||
        ONFIDroidmonyJITRetryCacheBytes(@"JIT: vm_remap: protection failure", (size_t)512 << 20) != 0 ||
        ![ONFIDroidmonyJITFailureDetail(noSpace, (size_t)512 << 20) containsString:@"512 MiB"] ||
        ![ONFIDroidmonyJITFailureDetail(@"no debugger is there", (size_t)512 << 20)
            containsString:@"no debugger is there"] ||
        ONFIDroidmonyRunExitDetail(0).length == 0 ||
        ![ONFIDroidmonyRunExitDetail(1) containsString:@"status=1"] ||
        ![ONFIDroidmonyRunExitDetail(1) containsString:@"重启"] ||
        ![ONFIDroidmonyRunExitDetail(1) containsString:@"宿主未闪退"] ||
        ![ONFIDroidmonyRunExitDetail(2) containsString:@"status=2"] ||
        ![ONFIDroidmonyRunExitDetail(2) containsString:@"未报告停止原因"] ||
        ![ONFIDroidmonyRunExitDetail(0) containsString:@"宿主停止或客体关机"] ||
        ![ONFIDroidmonyRunExitDetailForStatus(1, YES) containsString:@"客体请求重启"] ||
        [ONFIDroidmonyRunExitDetailForStatus(1, YES) containsString:@"宿主已请求停止"] ||
        ONFIDroidmonyRunExitDetailForStatus(9, NO).length == 0 ||
        ![ONFIDroidmonyRunExitDetailForStatus(0, YES) containsString:@"宿主已请求停止"] ||
        ![ONFLinuxConsoleStopReason(@"[    0.058000] kernarium compact init: upload header fields are invalid\n[    0.059000] Kernel panic - not syncing: Attempted to kill init! exitcode=0x00000100\n")
            isEqualToString:@"linux_panic_upload_header"] ||
        ![ONFLinuxConsoleStopReason(@"[    0.059000] Kernel panic - not syncing: Attempted to kill init!")
            isEqualToString:@"linux_panic"] ||
        ONFLinuxConsoleStopReason(@"kernarium compact init: upload header fields are invalid\n") ||
        ONFLinuxConsoleStopReason(@"[    0.059000] random text Kernel panic - not syncing: ignored\n") ||
        ![ONFIDroidmonyGuestStopDetail(1, NO, @"linux_panic_upload_header")
            containsString:@"上传协议头"] ||
        ![ONFIDroidmonyGuestStopDetail(1, NO, @"linux_panic") containsString:@"Linux 内核崩溃"] ||
        ![ONFIDroidmonyGuestStopDetail(1, NO, nil) containsString:@"客体请求重启"] ||
        ![ONFHostRuntimeStopDetail(@0) containsString:@"已结束"] ||
        ![ONFHostRuntimeStopDetail(@1) containsString:@"1"] ||
        ![ONFHostRuntimeStopDetail(nil) containsString:@"未报告"]) return NO;

    if (![ONFIDroidmonyExecutionDetail(NO, NO, NO, NO) containsString:@"尚未准备"] ||
        ![ONFIDroidmonyExecutionDetail(YES, YES, YES, YES) containsString:@"当前暂停"] ||
        ![ONFIDroidmonyExecutionDetail(YES, NO, NO, NO) containsString:@"尚未收到"] ||
        ![ONFIDroidmonyExecutionDetail(YES, NO, YES, NO) containsString:@"当前面板未就绪"] ||
        ![ONFIDroidmonyExecutionDetail(YES, NO, YES, YES) containsString:@"桌面就绪需另行确认"] ||
        ![ONFIDroidmonyJITReadyDetail((size_t)128 << 20, NO, YES, YES) containsString:@"128 MiB"]) return NO;
    return YES;
}
