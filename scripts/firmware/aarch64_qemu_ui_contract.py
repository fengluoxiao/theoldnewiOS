#!/usr/bin/env python3
"""Static contract for the embedded full-system display/input glue.

This checks source-level invariants only. Native compilation and an iOS27
Simulator/device run remain separate evidence boundaries.
"""
from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path


ROOT = Path(__file__).resolve().parents[2]
UI_HEADER = ROOT / "firmware/engine/aarch64_qemu_ui.h"
UI_SOURCE = ROOT / "firmware/engine/aarch64_qemu_ui.c"
SNAPSHOT_HEADER = ROOT / "firmware/engine/aarch64_frame_snapshot.h"
SNAPSHOT_SOURCE = ROOT / "firmware/engine/aarch64_frame_snapshot.c"
SNAPSHOT_TEST = ROOT / "tests/aarch64-frame-snapshot-test.c"
ENTRY = ROOT / "firmware/engine/aarch64_qemu_entry.c"
BUILDER = ROOT / "scripts/firmware/aarch64_ios_device_build.py"
EMBED = ROOT / "scripts/firmware/aarch64_ios_embed.py"

REQUIRED_EXPORTS = (
    "qemu_ios_bind_host_bridge",
    "qemu_ios_guest_started_cpu",
    "qemu_ios_guest_serial",
    "qemu_ios_ui_attach",
    "qemu_ios_ui_detach",
    "qemu_ios_ui_display_info",
    "qemu_ios_ui_copy_frame",
    "qemu_ios_ui_touch",
    "qemu_ios_ui_tablet_touch",
    "qemu_ios_ui_home",
    "qemu_ios_ui_shutdown",
    "onios_aarch64_host_full_system",
)


def sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def audit(output: Path) -> dict[str, object]:
    ui_source = UI_SOURCE.read_text(encoding="utf-8")
    snapshot_source = SNAPSHOT_SOURCE.read_text(encoding="utf-8")
    snapshot_header = SNAPSHOT_HEADER.read_text(encoding="utf-8")
    snapshot_test = SNAPSHOT_TEST.read_text(encoding="utf-8")
    entry = ENTRY.read_text(encoding="utf-8")
    builder = BUILDER.read_text(encoding="utf-8")
    embed = EMBED.read_text(encoding="utf-8")

    checks = {
        "display_refresh_drives_hw_update": (
            ".dpy_refresh = qemu_ui_refresh" in ui_source
            and "graphic_hw_update(dcl->con)" in ui_source
        ),
        "switch_and_updates_present": (
            ".dpy_gfx_switch = qemu_ui_gfx_switch" in ui_source
            and ".dpy_gfx_update = qemu_ui_gfx_update" in ui_source
        ),
        "only_xrgb8888_accepted": (
            "surface_format(surface) != PIXMAN_x8r8g8b8" in ui_source
            and "ONIOS_AARCH64_FRAME_FORMAT_XRGB8888" in snapshot_header
        ),
        "stride_is_repacked": (
            "destination + (size_t)row * destination_stride" in snapshot_source
            and "source + (size_t)row * source_stride" in snapshot_source
        ),
        "double_buffer_and_mutex": (
            "uint8_t *frames[2]" in snapshot_header
            and "pthread_mutex_t lock" in snapshot_header
            and "snapshot->published ^= 1u" in snapshot_source
        ),
        "snapshot_bounds_guard_before_subtraction": (
            "region_width <= 0 || region_height <= 0 ||"
            in snapshot_source
            and "x >= width || y >= height" in snapshot_source
            and "INT_MAX" in snapshot_test
            and "serial == 2" in snapshot_test
        ),
        "ui_lifecycle_serialized": (
            "if (session_active || attach_in_progress)" in ui_source
            and "attach_in_progress = true;" in ui_source
            and "if (!session_active || !snapshot_initialized)" in ui_source
        ),
        "touch_uses_qemu_main_loop_queue": (
            "aio_bh_new(context, qemu_ui_drain_bh, NULL)" in ui_source
            and "request_tail->next = request" in ui_source
            and "qemu_bh_schedule(request_bh)" in ui_source
            and "console_handle_touch_event(" in ui_source
            and "INPUT_MULTI_TOUCH_TYPE_BEGIN" in ui_source
            and "INPUT_MULTI_TOUCH_TYPE_UPDATE" in ui_source
            and "INPUT_MULTI_TOUCH_TYPE_END" in ui_source
        ),
        "tablet_compatibility_kept": (
            "qemu_input_queue_btn(console, INPUT_BUTTON_TOUCH" in ui_source
            and "qemu_ios_ui_tablet_touch" in ui_source
        ),
        "touch_releases_global_button": (
            "bool ended_active" in ui_source
            and "if (!any_active)" in ui_source
            and "qemu_input_queue_btn(console, INPUT_BUTTON_TOUCH, false);"
            in ui_source
        ),
        "home_and_shutdown_present": (
            "Q_KEY_CODE_HOME" in ui_source
            and "SHUTDOWN_CAUSE_HOST_QMP_QUIT" in ui_source
        ),
        "entry_attaches_and_detaches_ui": (
            "(void)qemu_ios_ui_attach();" in entry
            and "qemu_ios_ui_detach();" in entry
        ),
        "pl011_serial_hook_patched": (
            'pl011 = source / "hw/char/pl011.c"' in builder
            and "qemu_chr_fe_write_all(&s->chr, &data, 1)" in builder
            and "qemu_ios_guest_serial(data);" in builder
            and "void qemu_ios_guest_serial(uint8_t byte)" in entry
        ),
        "all_glue_objects_compiled": all(
            name in embed
            for name in (
                "aarch64_qemu_entry.c",
                "aarch64_host_bridge.c",
                "aarch64_qemu_ui.c",
                "aarch64_frame_snapshot.c",
            )
        ),
        "all_host_exports_listed": all(name in embed for name in REQUIRED_EXPORTS),
    }
    if not all(checks.values()):
        failed = [name for name, passed in checks.items() if not passed]
        raise RuntimeError("AArch64 QEMU UI contract failed: " + ", ".join(failed))

    report: dict[str, object] = {
        "schema": 1,
        "scope": (
            "static embedded display/input/serial glue contract; "
            "no native compilation or iOS execution proof"
        ),
        "checks": checks,
        "required_exports": list(REQUIRED_EXPORTS),
        "sources": {
            path.name: {"path": str(path), "sha256": sha256(path)}
            for path in (
                UI_HEADER,
                UI_SOURCE,
                SNAPSHOT_HEADER,
                SNAPSHOT_SOURCE,
                SNAPSHOT_TEST,
                ENTRY,
                BUILDER,
                EMBED,
            )
        },
        "native_compile_proven": False,
        "frame_delivery_proven": False,
        "input_delivery_proven": False,
        "ios_boot_proven": False,
    }
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(
        json.dumps(report, indent=2, sort_keys=True) + "\n", encoding="utf-8"
    )
    return report


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    print(json.dumps(audit(args.output), indent=2, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
