#!/usr/bin/env python3
"""Patch the pinned QEMU iOS JIT trap and readiness callback.

The pinned source emits legacy brk #0x69. StikJIT's universal.js rejects that
legacy trap and expects x16=1/0 with brk #0xf00d for preparation/detach. This
script changes the trap adapter and reports readiness after the real TCG
region is initialized. It does not enable JIT, attach a debugger, open a
pairing file, or execute QEMU.
"""
from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path

OLD = '''static void break_prepare_jit_region(mach_vm_address_t addr, size_t len)
{
    asm ("mov x0, %0\\n"
         "mov x1, %1\\n"
         "brk #0x69" :: "r" (addr), "r" (len) : "x0", "x1");
}'''
NEW = '''static void break_prepare_jit_region(mach_vm_address_t addr, size_t len)
{
    /* StikJIT universal.js: x16=1 prepares the RX region in x0/x1. */
    asm volatile ("mov x16, #1\\n"
                  "mov x0, %0\\n"
                  "mov x1, %1\\n"
                  "brk #0xf00d" :: "r" (addr), "r" (len)
                  : "x0", "x1", "x16", "memory");
}

static void break_detach_jit_debugger(void)
{
    /* StikJIT universal.js: x16=0 ends the debugger session. */
    asm volatile ("mov x16, #0\\n"
                  "brk #0xf00d" ::: "x16", "memory");
}'''
OLD_CALL = '            break_prepare_jit_region(buf_rx, size);'
NEW_CALL = '            break_prepare_jit_region(buf_rx, size);\n            break_detach_jit_debugger();'
REGION_INIT = '    tcg_region_initial_alloc__locked(&tcg_init_ctx);\n}'
REGION_INIT_READY = (
    '    tcg_region_initial_alloc__locked(&tcg_init_ctx);\n\n'
    '    /* Weak in standalone builds; the iOS embed opens its host execution gate\n'
    '     * only after the real TCG region and StikDebug protocol are complete. */\n'
    '    if (qemu_ios_jit_regions_ready) {\n'
    '        (void)qemu_ios_jit_regions_ready();\n'
    '    }\n'
    '}'
)
READY_DECL = ('/* Optional iOS embedded-host callback; absent in standalone QEMU. */\n'
              'extern int qemu_ios_jit_regions_ready(void) __attribute__((weak_import));\n')
VPHONE_REGION_INIT = '    tcg_region_initial_alloc__locked(&tcg_init_ctx);\n}'
VPHONE_READY_DECL = '''/* Optional iOS embedded-host callback; absent in standalone QEMU. */
#ifdef __APPLE__
#define QEMU_IOS_WEAK_IMPORT __attribute__((weak_import))
#else
#define QEMU_IOS_WEAK_IMPORT __attribute__((weak))
#endif
extern int qemu_ios_jit_regions_ready(void) QEMU_IOS_WEAK_IMPORT;
#if defined(CONFIG_DARWIN) && defined(__aarch64__)
static void qemu_ios_prepare_jit_region(uintptr_t addr, size_t len)
{
    /* StikJIT universal.js: x16=1 signs the executable RX mapping in x0/x1. */
    asm volatile("mov x16, #1\\n"
                 "mov x0, %0\\n"
                 "mov x1, %1\\n"
                 "brk #0xf00d" :: "r"(addr), "r"(len)
                 : "x0", "x1", "x16", "memory");
}

static void qemu_ios_detach_jit_debugger(void)
{
    /* StikJIT universal.js: x16=0 ends the debugger session. */
    asm volatile("mov x16, #0\\n"
                 "brk #0xf00d" ::: "x16", "memory");
}
#endif
'''
VPHONE_REGION_INIT_READY = '''    tcg_region_initial_alloc__locked(&tcg_init_ctx);

    /* QEMU vphone 10.2 allocates the Darwin split-WX TCG region here. */
    if (qemu_ios_jit_regions_ready) {
#if defined(CONFIG_DARWIN) && defined(__aarch64__)
        qemu_ios_prepare_jit_region(
            (uintptr_t)tcg_splitwx_to_rx(region.start_aligned), region.total_size);
        qemu_ios_detach_jit_debugger();
#endif
        (void)qemu_ios_jit_regions_ready();
    }
}'''
VPHONE_SIMULATOR_READY_DECL = '''/* Optional iOS embedded-host callback; absent in standalone QEMU. */
#ifdef __APPLE__
#define QEMU_IOS_WEAK_IMPORT __attribute__((weak_import))
#else
#define QEMU_IOS_WEAK_IMPORT __attribute__((weak))
#endif
extern int qemu_ios_jit_regions_ready(void) QEMU_IOS_WEAK_IMPORT;
'''
VPHONE_REGION_INIT_SIMULATOR_READY = '''    tcg_region_initial_alloc__locked(&tcg_init_ctx);

    /* The iOS Simulator executes host AArch64 TCG JIT natively. It has no
     * StikDebug session, so only the real-region readiness callback is used. */
    if (qemu_ios_jit_regions_ready) {
        (void)qemu_ios_jit_regions_ready();
    }
}'''

def sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()

def patch(source: Path, output: Path | None = None,
          host_kind: str = "device") -> dict:
    if host_kind not in {"device", "simulator"}:
        raise ValueError("host_kind must be device or simulator")
    source = source.resolve()
    if not source.is_file():
        raise FileNotFoundError(source)
    text = source.read_text(encoding="utf-8")
    before = sha(source)
    patch_mode = None
    if host_kind == "simulator" and \
            VPHONE_REGION_INIT_SIMULATOR_READY in text and \
            VPHONE_SIMULATOR_READY_DECL in text:
        changed = False
        patch_mode = 'qemu-vphone-simulator-native-jit'
    elif host_kind == "device" and \
            VPHONE_REGION_INIT_READY in text and VPHONE_READY_DECL in text:
        changed = False
        patch_mode = 'qemu-vphone-darwin-splitwx'
    elif NEW in text and NEW_CALL in text and REGION_INIT_READY in text and READY_DECL in text:
        changed = False
        patch_mode = 'qemu-ios-region-trap'
    elif OLD in text and host_kind == "simulator":
        raise RuntimeError(
            "Simulator-native JIT mode requires the pinned QEMU vphone split-WX region")
    elif OLD in text:
        text = text.replace(OLD, NEW, 1)
        if OLD_CALL not in text:
            raise RuntimeError("patched JIT trap body found, but call site was not recognized")
        text = text.replace(OLD_CALL, NEW_CALL, 1)
        if text.count(REGION_INIT) != 1:
            raise RuntimeError("TCG initial region hook was not recognized exactly once")
        include = '#include "host/cpuinfo.h"\n'
        if text.count(include) != 1:
            raise RuntimeError("TCG region include anchor was not recognized exactly once")
        text = text.replace(include, include + READY_DECL, 1)
        text = text.replace(REGION_INIT, REGION_INIT_READY, 1)
        source.write_text(text, encoding="utf-8")
        changed = True
        patch_mode = 'qemu-ios-region-trap'
    elif VPHONE_REGION_INIT in text:
        include = '#include "host/cpuinfo.h"\n'
        if text.count(include) != 1 or text.count(VPHONE_REGION_INIT) != 1:
            raise RuntimeError("QEMU vphone Darwin split-WX anchors were not recognized exactly once")
        if host_kind == "simulator":
            text = text.replace(include, include + VPHONE_SIMULATOR_READY_DECL, 1)
            text = text.replace(VPHONE_REGION_INIT,
                                VPHONE_REGION_INIT_SIMULATOR_READY, 1)
        else:
            text = text.replace(include, include + VPHONE_READY_DECL, 1)
            text = text.replace(VPHONE_REGION_INIT, VPHONE_REGION_INIT_READY, 1)
        source.write_text(text, encoding="utf-8")
        changed = True
        patch_mode = ('qemu-vphone-simulator-native-jit'
                      if host_kind == "simulator"
                      else 'qemu-vphone-darwin-splitwx')
    else:
        raise RuntimeError("pinned QEMU JIT trap body was not recognized; refusing a fuzzy patch")
    after = sha(source)
    result = {
        "schema": 1,
        "source": str(source),
        "before_sha256": before,
        "after_sha256": after,
        "changed": changed,
        "patch_mode": patch_mode,
        "host_kind": host_kind,
        "protocol": ({
            "prepare": {"x16": 1, "brk": "0xf00d", "arguments": ["x0=address", "x1=length"]},
            "detach": {"x16": 0, "brk": "0xf00d"},
        } if host_kind == "device" else {
            "simulator_native_tcg_jit": True,
            "stikdebug_required": False,
        }),
        "ready_callback": {
            "symbol": "qemu_ios_jit_regions_ready",
            "after": (["prepare breakpoint returned", "detach breakpoint returned",
                       "TCG initial region allocation completed"]
                      if host_kind == "device" else
                      ["TCG initial region allocation completed"]),
        },
        "legacy_trap_present": "brk #0x69" in text,
        "detach_call_present": (NEW_CALL in text or
                                'qemu_ios_detach_jit_debugger();' in text),
        "stikdebug_breakpoints_present": "brk #0xf00d" in text,
        "stikdebug_breakpoints_absent": "brk #0xf00d" not in text,
        "ready_callback_present": (
            (REGION_INIT_READY in text and READY_DECL in text) or
            (VPHONE_REGION_INIT_READY in text and VPHONE_READY_DECL in text) or
            (host_kind == "simulator" and
             VPHONE_REGION_INIT_SIMULATOR_READY in text and
             VPHONE_SIMULATOR_READY_DECL in text)),
        "guest_execution": False,
        "host_tcg_jit_protocol": (
            "enabled-after-external-debugger-region-prepare-and-detach"
            if host_kind == "device" else
            "native-simulator-tcg-jit-without-stikdebug"),
        "guest_aot": False,
    }
    if (result["legacy_trap_present"] or
            (host_kind == "device" and not result["detach_call_present"]) or
            (host_kind == "device" and not result["stikdebug_breakpoints_present"]) or
            (host_kind == "simulator" and not result["stikdebug_breakpoints_absent"]) or
            not result["ready_callback_present"]):
        raise RuntimeError("universal prepare/detach/readiness protocol is incomplete")
    if output:
        output.parent.mkdir(parents=True, exist_ok=True)
        output.write_text(json.dumps(result, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    return result

if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source", type=Path, help="pinned QEMU tcg/region.c")
    parser.add_argument("--output", type=Path)
    parser.add_argument("--host-kind", choices=("device", "simulator"), default="device")
    args = parser.parse_args()
    print(json.dumps(patch(args.source, args.output, args.host_kind),
                     indent=2, sort_keys=True))
