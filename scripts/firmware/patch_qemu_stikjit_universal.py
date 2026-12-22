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

def sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()

def patch(source: Path, output: Path | None = None) -> dict:
    source = source.resolve()
    if not source.is_file():
        raise FileNotFoundError(source)
    text = source.read_text(encoding="utf-8")
    before = sha(source)
    if NEW in text and NEW_CALL in text and REGION_INIT_READY in text and READY_DECL in text:
        changed = False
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
    else:
        raise RuntimeError("pinned QEMU JIT trap body was not recognized; refusing a fuzzy patch")
    after = sha(source)
    result = {
        "schema": 1,
        "source": str(source),
        "before_sha256": before,
        "after_sha256": after,
        "changed": changed,
        "protocol": {
            "prepare": {"x16": 1, "brk": "0xf00d", "arguments": ["x0=address", "x1=length"]},
            "detach": {"x16": 0, "brk": "0xf00d"},
        },
        "ready_callback": {
            "symbol": "qemu_ios_jit_regions_ready",
            "after": ["prepare breakpoint returned", "detach breakpoint returned",
                      "TCG initial region allocation completed"],
        },
        "legacy_trap_present": "brk #0x69" in text,
        "detach_call_present": NEW_CALL in text,
        "ready_callback_present": REGION_INIT_READY in text and READY_DECL in text,
        "guest_execution": False,
        "host_tcg_jit_protocol": "enabled-after-external-debugger-region-prepare-and-detach",
        "guest_aot": False,
    }
    if (result["legacy_trap_present"] or not result["detach_call_present"] or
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
    args = parser.parse_args()
    print(json.dumps(patch(args.source, args.output), indent=2, sort_keys=True))
