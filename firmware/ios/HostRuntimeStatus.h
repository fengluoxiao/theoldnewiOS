#pragma once

#import <Foundation/Foundation.h>
#include <mach/mach_error.h>
#include <mach/kern_return.h>
#include <stddef.h>

static NSString *const ONFIDroidmonyErrorDomain = @"OldNewFirmware.IDroidmony";
static NSString *const ONFIDroidmonyRawExitStatusKey = @"guest_exit_status";
static NSString *const ONFIDroidmonyHostStopRequestedKey = @"host_stop_requested";
enum { ONFIDroidmonyJITErrorCode = 7 };

static inline BOOL ONFIDroidmonyJITNoSpace(NSString *detail) {
    NSString *noSpace = [NSString stringWithFormat:@"JIT: vm_remap: %s",
        mach_error_string(KERN_NO_SPACE)];
    return [detail isEqualToString:noSpace];
}

static inline size_t ONFIDroidmonyJITRetryCacheBytes(NSString *detail,
                                                    size_t cacheBytes) {
    if (!ONFIDroidmonyJITNoSpace(detail)) return 0;
    switch (cacheBytes) {
        case 512ULL << 20: return 256ULL << 20;
        case 256ULL << 20: return 128ULL << 20;
        default: return 0;
    }
}

static inline NSString *ONFIDroidmonyJITFailureDetail(NSString *detail, size_t cacheBytes) {
    if (ONFIDroidmonyJITNoSpace(detail)) return [NSString stringWithFormat:
        @"JIT 无法映射 %zu MiB 代码缓存：宿主虚拟地址空间不足。客体尚未启动；此错误不能判断 StikDebug 授权状态。",
        cacheBytes >> 20];
    return [NSString stringWithFormat:@"iDroidmony JIT 准备失败：%@",
        detail.length ? detail : @"未报告具体原因"];
}

static inline NSString *ONFIDroidmonyExecutionDetail(BOOL prepared, BOOL paused,
                                                    BOOL receivedFrame, BOOL panelReady) {
    if (!prepared) return @"iDroidmony ARM64 JIT 尚未准备；调试器附加不表示代码缓存已就绪。";
    if (paused) return @"iDroidmony ARM64 JIT 已准备；客体当前暂停。";
    if (panelReady) return @"iDroidmony ARM64 JIT 已准备；已收到面板帧，iOS 桌面就绪需另行确认。";
    if (receivedFrame) return @"iDroidmony ARM64 JIT 已准备；曾收到面板帧，当前面板未就绪。";
    return @"iDroidmony ARM64 JIT 已准备；尚未收到首个面板帧。";
}

static inline NSString *ONFIDroidmonyJITReadyDetail(size_t cacheBytes, BOOL paused,
                                                    BOOL receivedFrame, BOOL panelReady) {
    NSString *state = ONFIDroidmonyExecutionDetail(YES, paused, receivedFrame, panelReady);
    return cacheBytes ? [NSString stringWithFormat:@"%@ JIT 代码缓存 %zu MiB。",
        state, cacheBytes >> 20] : state;
}

static inline NSString *ONFIDroidmonyRunExitDetail(int status) {
    switch (status) {
        case 0: return @"引擎已结束运行（status=0）；不能据此区分宿主停止或客体关机。";
        case 1: return @"客体请求重启（status=1），宿主未闪退。请完全重开宿主再启动；数据盘会保留。";
        case 2: return @"iDroidmony 引擎退出（status=2）；未报告停止原因。";
        default: return [NSString stringWithFormat:
            @"iDroidmony 引擎退出（status=%d）；未确认客体关机。", status];
    }
}

static inline NSString *ONFIDroidmonyRunExitDetailForStatus(int status, BOOL hostStopRequested) {
    NSString *detail = ONFIDroidmonyRunExitDetail(status);
    return hostStopRequested && status == 0
        ? @"引擎已结束运行（status=0）；宿主已请求停止，未单独确认客体已关机。"
        : detail;
}

static inline NSString *ONFHostRuntimeStopDetail(id result) {
    if ([result isKindOfClass:NSError.class]) return ((NSError *)result).localizedDescription;
    if ([result isKindOfClass:NSNumber.class]) {
        return [result isEqual:@0] ? @"运行已结束。"
            : [NSString stringWithFormat:@"退出状态 %@。", result];
    }
    return [result description] ?: @"未报告退出原因";
}
