#!/usr/bin/env python3
"""Patch pinned UniXNU-qemu VirtioInput.cpp for ten-finger VirtIO input.

The upstream driver accepts QEMU's single-finger virtio-tablet, while QEMU's
generic virtual-touch path emits ABS_MT_SLOT / ABS_MT_TRACKING_ID /
ABS_MT_POSITION_X/Y events.  This patch teaches the guest driver both event
layouts and publishes one consistent finger set through UniXNU's existing
TouchState sequence lock. Contacts receive stable, unique 8-bit report
identifiers, repeated tracking-id updates are idempotent, and the legacy
virtio-tablet path remains intact. It is tied to the exact upstream source
hash and refuses unknown revisions instead of applying fuzzy edits.
"""

from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path
import sys


UPSTREAM_COMMIT = "97b75b1f63c6b7e895cd7646029db741d5fe5488"
UPSTREAM_RELATIVE = Path("package/VirtioInput.cpp")
UPSTREAM_SHA256 = "9f5501856b57811902308211445f891ef762fbddd5a66adff6c23b316e0184f1"
PATCHED_SHA256 = "8f2caec532cb7b984449277e255e5b404139751760e5b80b66c15982ce1fe804"
PATCH_MARKER = "// OldNewiOS patch: virtio-tablet + ten-finger virtio-multitouch."

OLD_CONSTANTS = """constexpr uint16_t kAbsX = 0, kAbsY = 1, kBtnLeft = 0x110, kBtnTouch = 0x14a, kKeyHome = 102, kKeyF1 = 59;
constexpr int kTouchWidth = 30480, kTouchHeight = 20320;   // the axes of TouchState.cpp's finger set
"""

NEW_CONSTANTS = """constexpr uint16_t kAbsX = 0, kAbsY = 1, kBtnLeft = 0x110, kBtnTouch = 0x14a, kKeyHome = 102, kKeyF1 = 59;
constexpr uint16_t kAbsMtSlot = 0x2f, kAbsMtPositionX = 0x35, kAbsMtPositionY = 0x36, kAbsMtTrackingId = 0x39;
constexpr unsigned kMaxFingers = 10;                       // NativeHidInput's ten-finger digitizer capacity
constexpr int kTouchWidth = 30480, kTouchHeight = 20320;   // the axes of TouchState.cpp's finger set
"""

OLD_DEVICE_HEAD = """struct Device {
    IOMemoryMap *mapping = nullptr;
    uintptr_t registers = 0;
    IOBufferMemoryDescriptor *ring = nullptr, *events = nullptr;
    uint16_t available = 0, used = 0;
    uint32_t maxX = 0x7fff, maxY = 0x7fff;
    uint32_t x = 0, y = 0;
    bool button = false, touching = false;
"""

NEW_DEVICE_HEAD = """struct Contact {
    bool active = false;
    unsigned reportId = 0;
    uint32_t trackingId = 0;
    uint32_t x = 0, y = 0;
};

struct Device {
    IOMemoryMap *mapping = nullptr;
    uintptr_t registers = 0;
    IOBufferMemoryDescriptor *ring = nullptr, *events = nullptr;
    uint16_t available = 0, used = 0;
    uint32_t maxX = 0x7fff, maxY = 0x7fff;
    uint32_t x = 0, y = 0, currentSlot = 0;
    Contact contacts[kMaxFingers];
    bool button = false, touching = false, multitouch = false;
"""

OLD_AXIS_SETUP = (
    "        maxX = axisMaximum(kAbsX, 0x7fff); maxY = axisMaximum(kAbsY, 0x7fff);\n"
)

NEW_AXIS_SETUP = """        maxX = axisMaximum(kAbsX, 0);
        if (!maxX) maxX = axisMaximum(kAbsMtPositionX, 0x7fff);
        maxY = axisMaximum(kAbsY, 0);
        if (!maxY) maxY = axisMaximum(kAbsMtPositionY, 0x7fff);
"""

OLD_PUBLISH_AND_HANDLE = """    void publish() {
        uint32_t seq = native_touch_seq;
        native_touch_seq = seq | 1; __asm__ volatile("dmb ish" ::: "memory");
        if (button) {
            native_touch_ids[0] = 1;
            native_touch_xs[0] = (int)((uint64_t)(x > maxX ? maxX : x) * (kTouchWidth - 1) / maxX);
            native_touch_ys[0] = (int)((uint64_t)(y > maxY ? maxY : y) * (kTouchHeight - 1) / maxY);
            native_touch_count = 1;
        } else {
            native_touch_count = 0;
        }
        __asm__ volatile("dmb ish" ::: "memory"); native_touch_seq = (seq | 1) + 1;
        native_virtio_input_touches = native_virtio_input_touches + 1;
        native_touch_published();
    }
    void handle(const Event &event) {
        native_virtio_input_events = native_virtio_input_events + 1;
        if (event.type == kEvAbs && event.code == kAbsX) x = event.value;
        else if (event.type == kEvAbs && event.code == kAbsY) y = event.value;
        else if (event.type == kEvKey && (event.code == kBtnLeft || event.code == kBtnTouch)) button = event.value != 0;
        else if (event.type == kEvKey && (event.code == kKeyHome || event.code == kKeyF1)) {
            native_virtio_input_keys = native_virtio_input_keys + 1;
            if (event.value == 1 && !native_hid_input_command) native_hid_input_command = 1;   // NativeHidInput presses and releases
        } else if (event.type == kEvSyn) {
            // A touch moves while the button is down, and ends once when it comes up.
            if (button || touching) publish();
            touching = button;
        }
    }
"""

NEW_PUBLISH_AND_HANDLE = """    static uint32_t scale(uint32_t value, uint32_t maximum, uint32_t width) {
        if (!maximum || !width) return 0;
        if (value > maximum) value = maximum;
        return (uint32_t)((uint64_t)value * (width - 1) / maximum);
    }
    unsigned allocateReportId(unsigned slot) const {
        // HID Report 3 carries an 8-bit Contact Identifier. Assign a stable,
        // unique 1..255 identifier here so arbitrary QEMU tracking ids and
        // long sessions cannot collide after the HID layer truncates to
        // eight bits. kMaxFingers is ten, so a candidate always exists.
        for (unsigned candidate = 1; candidate <= 255; ++candidate) {
            bool used = false;
            for (unsigned i = 0; i < kMaxFingers; ++i) {
                if (i != slot && contacts[i].active && contacts[i].reportId == candidate) {
                    used = true;
                    break;
                }
            }
            if (!used) return candidate;
        }
        return 1;
    }
    unsigned activeContacts() const {
        if (!multitouch) return button ? 1 : 0;
        unsigned count = 0;
        for (unsigned slot = 0; slot < kMaxFingers; ++slot)
            if (contacts[slot].active) ++count;
        return count;
    }
    void publish() {
        uint32_t seq = native_touch_seq;
        native_touch_seq = seq | 1; __asm__ volatile("dmb ish" ::: "memory");
        unsigned count = 0;
        if (multitouch) {
            // Keep slot order stable in the published frame. Each contact's
            // reportId stays stable across moves even though the HID producer
            // packs active contacts into the lowest published slots.
            for (unsigned slot = 0; slot < kMaxFingers && count < kMaxFingers; ++slot) {
                const Contact &contact = contacts[slot];
                if (!contact.active) continue;
                native_touch_ids[count] = (int)contact.reportId;
                native_touch_xs[count] = (int)scale(contact.x, maxX, kTouchWidth);
                native_touch_ys[count] = (int)scale(contact.y, maxY, kTouchHeight);
                ++count;
            }
        } else if (button) {
            native_touch_ids[0] = 1;
            native_touch_xs[0] = (int)scale(x, maxX, kTouchWidth);
            native_touch_ys[0] = (int)scale(y, maxY, kTouchHeight);
            count = 1;
        }
        native_touch_count = count;
        __asm__ volatile("dmb ish" ::: "memory"); native_touch_seq = (seq | 1) + 1;
        native_virtio_input_touches = native_virtio_input_touches + 1;
        native_touch_published();
    }
    void handle(const Event &event) {
        native_virtio_input_events = native_virtio_input_events + 1;
        if (event.type == kEvAbs) {
            if (event.code == kAbsX) x = event.value;
            else if (event.code == kAbsY) y = event.value;
            else if (event.code == kAbsMtSlot) {
                multitouch = true;
                currentSlot = event.value < kMaxFingers ? event.value : kMaxFingers;
            } else if (event.code == kAbsMtTrackingId) {
                multitouch = true;
                if (currentSlot < kMaxFingers) {
                    Contact &contact = contacts[currentSlot];
                    if (event.value == 0xffffffffU) {
                        contact = Contact();                       // Linux MT release marker (-1)
                    } else if (!contact.active || contact.trackingId != event.value) {
                        const unsigned reportId = allocateReportId(currentSlot);
                        contact = Contact();
                        contact.active = true;
                        contact.trackingId = event.value;
                        contact.reportId = reportId;
                    }
                }
            } else if (event.code == kAbsMtPositionX) {
                multitouch = true;
                if (currentSlot < kMaxFingers) contacts[currentSlot].x = event.value;
            } else if (event.code == kAbsMtPositionY) {
                multitouch = true;
                if (currentSlot < kMaxFingers) contacts[currentSlot].y = event.value;
            }
        } else if (event.type == kEvKey && (event.code == kBtnLeft || event.code == kBtnTouch)) {
            button = event.value != 0;
        } else if (event.type == kEvKey && (event.code == kKeyHome || event.code == kKeyF1)) {
            native_virtio_input_keys = native_virtio_input_keys + 1;
            if (event.value == 1 && !native_hid_input_command) native_hid_input_command = 1;   // NativeHidInput presses and releases
        } else if (event.type == kEvSyn) {
            // One SYN_REPORT is one coherent frame.  Publish every multitouch
            // frame, including the final empty frame that lifts vanished ids.
            const unsigned active = activeContacts();
            if (active || touching) publish();
            touching = active != 0;
        }
    }
"""

REPLACEMENTS = (
    ("constants", OLD_CONSTANTS, NEW_CONSTANTS),
    ("device_head", OLD_DEVICE_HEAD, NEW_DEVICE_HEAD),
    ("axis_setup", OLD_AXIS_SETUP, NEW_AXIS_SETUP),
    ("publish_and_handle", OLD_PUBLISH_AND_HANDLE, NEW_PUBLISH_AND_HANDLE),
)


def sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def replace_once(text: str, old: str, new: str, label: str) -> str:
    count = text.count(old)
    if count != 1:
        raise ValueError(f"{label}: expected exactly one anchor, found {count}")
    return text.replace(old, new, 1)


def transform_source(text: str) -> tuple[str, dict[str, object]]:
    """Return the patched source and a small, deterministic change report."""
    normalized = text.replace("\r\n", "\n")
    if PATCH_MARKER in normalized:
        raise ValueError("source already contains the OldNewiOS multitouch marker")
    if "#include <IOKit/IOService.h>" not in normalized:
        raise ValueError("source is not the pinned UniXNU VirtioInput.cpp")
    changed = normalized
    for label, old, new in REPLACEMENTS:
        changed = replace_once(changed, old, new, label)
    marker_anchor = "// SPDX-License-Identifier: BSD-2-Clause-Patent\n"
    changed = replace_once(
        changed,
        marker_anchor,
        marker_anchor + PATCH_MARKER + "\n",
        "license_marker",
    )
    audit_patched_text(changed)
    return changed, {
        "upstream_commit": UPSTREAM_COMMIT,
        "replacements": [label for label, _, _ in REPLACEMENTS] + ["license_marker"],
        "patched_sha256": sha256_bytes(changed.encode("utf-8")),
        "patched_bytes": len(changed.encode("utf-8")),
    }


def audit_patched_text(text: str) -> None:
    required = {
        "multitouch_marker": PATCH_MARKER in text,
        "ten_contact_limit": "constexpr unsigned kMaxFingers = 10;" in text,
        "slot_axis": "kAbsMtSlot = 0x2f" in text,
        "position_x_axis": "kAbsMtPositionX = 0x35" in text,
        "position_y_axis": "kAbsMtPositionY = 0x36" in text,
        "tracking_id_axis": "kAbsMtTrackingId = 0x39" in text,
        "slot_dispatch": "event.code == kAbsMtSlot" in text,
        "tracking_dispatch": "event.code == kAbsMtTrackingId" in text,
        "position_dispatch": "event.code == kAbsMtPositionX" in text,
        "release_tracking_id": "event.value == 0xffffffffU" in text,
        "idempotent_tracking_update": "contact.trackingId != event.value" in text,
        "contact_active_flag": "if (contacts[slot].active) ++count;" in text,
        "stable_report_ids": "allocateReportId(currentSlot)" in text,
        "report_id_publish": "native_touch_ids[count] = (int)contact.reportId;" in text,
        "bounded_publish": "count < kMaxFingers" in text,
        "final_empty_frame": "if (active || touching) publish();" in text,
        "sequence_begin": "native_touch_seq = seq | 1;" in text,
        "sequence_end": "native_touch_seq = (seq | 1) + 1;" in text,
        "touch_state_width": "kTouchWidth = 30480" in text,
        "touch_state_height": "kTouchHeight = 20320" in text,
        "home_key": "kKeyHome = 102" in text,
        "function_key": "kKeyF1 = 59" in text,
        "plain_mmio_load": '__asm__ volatile("ldr %w0, [%1]"' in text,
        "plain_mmio_store": '__asm__ volatile("str %w0, [%1]\\n\\tdsb oshst"' in text,
        "single_finger_compat": "} else if (button) {" in text and "native_touch_ids[0] = 1;" in text,
        "no_fixed_single_count": "native_touch_count = 1;" not in text,
    }
    failed = [name for name, passed in required.items() if not passed]
    if failed:
        raise ValueError("patched source failed static audit: " + ", ".join(failed))


def resolve_source(path: Path) -> Path:
    path = path.resolve()
    if path.is_dir():
        path = path / UPSTREAM_RELATIVE
    if not path.is_file():
        raise FileNotFoundError(path)
    return path


def apply(source: Path, *, output: Path | None = None, check: bool = False) -> dict[str, object]:
    path = resolve_source(source)
    raw = path.read_bytes()
    before = sha256_bytes(raw)
    try:
        text = raw.decode("utf-8")
    except UnicodeDecodeError as error:
        raise ValueError("VirtioInput.cpp is not UTF-8") from error
    normalized = text.replace("\r\n", "\n")
    already_patched = PATCH_MARKER in normalized
    expected_upstream = UPSTREAM_SHA256
    if already_patched:
        if before != PATCHED_SHA256:
            raise ValueError(
                f"VirtioInput.cpp contains the patch marker but sha256 {before} "
                f"is not the pinned patched source {PATCHED_SHA256}"
            )
        audit_patched_text(normalized)
        report = {
            "schema": 1,
            "status": "already-patched",
            "source": str(path),
            "upstream_commit": UPSTREAM_COMMIT,
            "upstream_sha256": expected_upstream,
            "before_sha256": before,
            "after_sha256": before,
            "changed": False,
            "native_build_verified": False,
            "guest_boot_verified": False,
        }
    else:
        if before != expected_upstream:
            raise ValueError(
                f"VirtioInput.cpp sha256 {before} is not pinned upstream "
                f"{expected_upstream}"
            )
        patched, changes = transform_source(text)
        after_bytes = patched.encode("utf-8")
        after = sha256_bytes(after_bytes)
        if after != PATCHED_SHA256:
            raise ValueError(
                f"patched VirtioInput.cpp sha256 {after} does not match pinned "
                f"result {PATCHED_SHA256}"
            )
        if check:
            report = {
                "schema": 1,
                "status": "would-patch",
                "source": str(path),
                "upstream_commit": UPSTREAM_COMMIT,
                "upstream_sha256": expected_upstream,
                "before_sha256": before,
                "after_sha256": after,
                "changed": False,
                "native_build_verified": False,
                "guest_boot_verified": False,
                **changes,
            }
            return report
        destination = output.resolve() if output else path
        destination.parent.mkdir(parents=True, exist_ok=True)
        destination.write_bytes(after_bytes)
        report = {
            "schema": 1,
            "status": "patched",
            "source": str(path),
            "output": str(destination),
            "upstream_commit": UPSTREAM_COMMIT,
            "upstream_sha256": expected_upstream,
            "before_sha256": before,
            "after_sha256": after,
            "changed": True,
            "native_build_verified": False,
            "guest_boot_verified": False,
            **changes,
        }
    return report


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--source",
        required=True,
        type=Path,
        help="UniXNU-qemu checkout (or its package/VirtioInput.cpp)",
    )
    parser.add_argument("--output", type=Path, default=None)
    parser.add_argument("--report", type=Path, default=None)
    parser.add_argument(
        "--check",
        action="store_true",
        help="validate and report the expected result without writing",
    )
    args = parser.parse_args()
    report = apply(args.source, output=args.output, check=args.check)
    rendered = json.dumps(report, indent=2, sort_keys=True) + "\n"
    if args.report:
        args.report.parent.mkdir(parents=True, exist_ok=True)
        args.report.write_text(rendered, encoding="utf-8")
    print(rendered, end="")
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except (FileNotFoundError, ValueError, OSError) as error:
        print(f"patch_unixnu_multitouch: {error}", file=sys.stderr)
        raise SystemExit(2)
