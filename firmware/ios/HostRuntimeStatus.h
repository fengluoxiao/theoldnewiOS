#pragma once

#import <Foundation/Foundation.h>
#include <mach/mach_error.h>
#include <mach/kern_return.h>
#include <stddef.h>

static inline BOOL ONFIDroidmonyJITNoSpace(NSString *detail) {
    NSString *noSpace = [NSString stringWithFormat:@"JIT: vm_remap: %s",
        mach_error_string(KERN_NO_SPACE)];
    return [detail isEqualToString:noSpace];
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
    if (!prepared) return @"iDroidmony ARM64 JIT 尚未准备。";
    if (paused) return @"iDroidmony ARM64 JIT 已准备；客体当前暂停。";
    if (panelReady) return @"iDroidmony ARM64 JIT 已准备；已收到面板帧，iOS 桌面就绪需另行确认。";
    if (receivedFrame) return @"iDroidmony ARM64 JIT 已准备；曾收到面板帧，当前面板未就绪。";
    return @"iDroidmony ARM64 JIT 已准备；尚未收到首个面板帧。";
}

static inline NSString *ONFIDroidmonyRunExitDetail(int status) {
    switch (status) {
        case 0: return @"引擎已结束运行（status=0）。";
        case 1: return @"客体请求重启（status=1），本次运行已结束。";
        case 2: return @"iDroidmony 引擎异常退出（status=2）；未确认客体关机。";
        default: return [NSString stringWithFormat:
            @"iDroidmony 引擎退出（status=%d）；未确认客体关机。", status];
    }
}

static inline NSString *ONFHostRuntimeStopDetail(id result) {
    if ([result isKindOfClass:NSError.class]) return ((NSError *)result).localizedDescription;
    if ([result isKindOfClass:NSNumber.class]) {
        return [result isEqual:@0] ? @"运行已结束。"
            : [NSString stringWithFormat:@"退出状态 %@。", result];
    }
    return [result description] ?: @"未报告退出原因";
}
