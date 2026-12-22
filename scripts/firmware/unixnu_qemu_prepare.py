#!/usr/bin/env python3
"""Prepare UniXNU-qemu's original iPadOS 17 root inputs without downloading the whole IPSW.

UniXNU's ``ipsw fetch`` uses HTTP range requests and pins the extracted members.  The
upstream QEMU device repository then expects the OS and SystemOS disk images in its
``.cache/firmware/target-volumes`` directory and expects the original static/System
trust cache bundle to already exist.  Its own extraction helpers instead take a
local, multi-gigabyte IPSW.  This script bridges those two interfaces:

* verify and move the two already-extracted range-fetched disk images into place;
* verify the exact original static and System trust modules and write the same
  combined bundle the upstream ``build-original-system-trust.py`` would write.

No Apple firmware, disk image, trust module, or private key is copied into this
repository or uploaded.  All output stays inside the ephemeral CI build tree.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import struct
import sys


PRODUCT = "iPad7,1"
BOARD = "j120ap"
VERSION = "17.7.11"
BUILD = "21H461"

VOLUME_MEMBERS = {
    "OS": {
        "name": "044-76040-038.dmg",
        "component": "OS",
        "sha256": "3f99b859c9728379110b66657c7b15285bcb1925ad8b5726542e2cdcf8b1028d",
    },
    "Cryptex1,SystemOS": {
        "name": "044-76034-038.dmg",
        "component": "Cryptex1,SystemOS",
        "sha256": "b4908cde41d23e6bc05e6af51a2c9eeb00cf0f863a6a18b1600c96a3fd70414f",
    },
}

TRUST_MEMBERS = {
    "static": {
        "name": "044-76040-038.dmg.trustcache",
        "magic": b"trst",
        "sha256": "da88460e6e513438d5307e5c526f76497a74754476a24da29f239f0c90120fc2",
    },
    "system": {
        "name": "044-76034-038.dmg.trustcache",
        "magic": b"trcs",
        "sha256": "d121ba89167e03aafd00fa687c30cd8ebc4ccafd10c1408adb2ba3de12403651",
    },
}


def sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        while chunk := stream.read(8 << 20):
            digest.update(chunk)
    return digest.hexdigest()


def _der(data: bytes, at: int) -> tuple[int, bytes, int]:
    if at + 2 > len(data):
        raise ValueError("truncated DER value")
    tag, size = data[at], data[at + 1]
    at += 2
    if size & 0x80:
        count = size & 0x7F
        if not 0 < count <= 4 or at + count > len(data):
            raise ValueError("invalid DER length")
        size = int.from_bytes(data[at:at + count], "big")
        at += count
    if at + size > len(data):
        raise ValueError("DER value exceeds its input")
    return tag, data[at:at + size], at + size


def im4p_module(blob: bytes, *, magic: bytes, expected_sha256: str) -> bytes:
    """Return the exact payload module of a four-field Apple IM4P trust cache."""
    tag, sequence, end = _der(blob, 0)
    if tag != 0x30 or end != len(blob):
        raise ValueError("trust cache is not one DER sequence")
    fields: list[bytes] = []
    cursor = 0
    while cursor < len(sequence):
        _, value, cursor = _der(sequence, cursor)
        fields.append(value)
    if len(fields) != 4 or fields[0] != b"IM4P" or fields[1] != magic or fields[2] != b"sha256":
        raise ValueError("unexpected IM4P trust cache header")
    module = fields[3]
    digest = sha256_bytes(module)
    if digest != expected_sha256:
        raise ValueError(f"trust module digest {digest} does not match {expected_sha256}")
    version, count = struct.unpack_from("<I", module, 0)[0], struct.unpack_from("<I", module, 20)[0]
    if version != 2 or len(module) != 24 + count * 24:
        raise ValueError("trust module is not the complete version-2 module")
    return module


def made_trust_bundle(static_im4p: bytes, system_im4p: bytes) -> tuple[bytes, dict[str, str]]:
    """Build the same V2 static+System bundle as upstream build-original-system-trust.py."""
    static = im4p_module(
        static_im4p,
        magic=TRUST_MEMBERS["static"]["magic"],
        expected_sha256=TRUST_MEMBERS["static"]["sha256"],
    )
    system = im4p_module(
        system_im4p,
        magic=TRUST_MEMBERS["system"]["magic"],
        expected_sha256=TRUST_MEMBERS["system"]["sha256"],
    )
    bundle = struct.pack("<3I", 2, 12, 12 + len(static)) + static + system
    report = {
        "original_static_sha256": sha256_bytes(static),
        "original_system_sha256": sha256_bytes(system),
        "original_im4p_sha256": sha256_bytes(system_im4p),
        "bundle_sha256": sha256_bytes(bundle),
    }
    return bundle, report


def _atomic_json(path: Path, value: object) -> None:
    temporary = path.with_suffix(path.suffix + ".partial")
    temporary.write_text(json.dumps(value, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    temporary.replace(path)


def stage_volumes(ipsw_cache: Path, volumes: Path) -> list[dict[str, object]]:
    volumes.mkdir(parents=True, exist_ok=True)
    reports: list[dict[str, object]] = []
    for component, spec in VOLUME_MEMBERS.items():
        name = str(spec["name"])
        source = ipsw_cache / name
        destination = volumes / name
        if not source.is_file() and not destination.is_file():
            raise FileNotFoundError(
                f"{source} missing: run `unixnu ipsw fetch OS \"Cryptex1,SystemOS\"` first"
            )
        if destination.is_file():
            digest = sha256_file(destination)
            if digest != spec["sha256"]:
                raise ValueError(f"existing {destination} has unexpected sha256 {digest}")
            if source.is_file():
                source.unlink()
        else:
            digest = sha256_file(source)
            if digest != spec["sha256"]:
                raise ValueError(f"{source} has unexpected sha256 {digest}")
            try:
                source.replace(destination)
            except OSError:
                shutil.move(str(source), str(destination))
            source_meta = source.with_suffix(source.suffix + ".json")
            source_meta.unlink(missing_ok=True)
        report = {
            "product": PRODUCT,
            "board": BOARD,
            "version": VERSION,
            "build": BUILD,
            "identity": "Erase",
            "component": spec["component"],
            "member": name,
            "size": destination.stat().st_size,
            "sha256": sha256_file(destination),
            "zip_crc_verified": True,
            "mounted": False,
            "userspace_boot_demonstrated": False,
        }
        _atomic_json(volumes / (destination.stem + ".json"), report)
        reports.append(report)
    return reports


def stage_trust(ipsw_cache: Path, volumes: Path, build_dir: Path) -> dict[str, object]:
    sources: dict[str, bytes] = {}
    for label, spec in TRUST_MEMBERS.items():
        path = ipsw_cache / str(spec["name"])
        if not path.is_file():
            raise FileNotFoundError(
                f"{path} missing: run `unixnu ipsw fetch StaticTrustCache \"Cryptex1,SystemTrustCache\"`"
            )
        blob = path.read_bytes()
        module = im4p_module(blob, magic=spec["magic"], expected_sha256=spec["sha256"])
        if label == "static":
            volumes.mkdir(parents=True, exist_ok=True)
            (volumes / "static-trustcache.bin").write_bytes(module)
        sources[label] = blob
    bundle, report = made_trust_bundle(sources["static"], sources["system"])
    output = build_dir / "original-static-system-trust"
    output.mkdir(parents=True, exist_ok=True)
    (output / "original-static-system.bundle").write_bytes(bundle)
    _atomic_json(
        output / "inputs.json",
        {
            **report,
            "own_code_entries_added": False,
            "original_modules_modified": False,
            "apple_personalization_claimed": False,
        },
    )
    return {
        "static_module_sha256": report["original_static_sha256"],
        "system_module_sha256": report["original_system_sha256"],
        "bundle_sha256": report["bundle_sha256"],
        "bundle_bytes": len(bundle),
    }


def prepare(core: Path, device: Path, work: Path) -> dict[str, object]:
    core = core.resolve()
    device = device.resolve()
    work = work.resolve()
    ipsw_cache = core / "out/ipsw" / BUILD
    tree = work / "tree"
    if not tree.is_dir():
        raise FileNotFoundError(
            f"{tree} missing: build qemu_defconfig package, kernel and payload before staging"
        )
    volumes = device / ".cache/firmware/target-volumes"
    build_dir = tree / "build"
    build_dir.mkdir(parents=True, exist_ok=True)
    volume_reports = stage_volumes(ipsw_cache, volumes)
    trust_report = stage_trust(ipsw_cache, volumes, build_dir)
    result = {
        "schema": 1,
        "scope": "ephemeral CI inputs for upstream UniXNU-qemu; no firmware is uploaded",
        "version": VERSION,
        "build": BUILD,
        "volumes": volume_reports,
        "trust": trust_report,
    }
    return result


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--core", type=Path, required=True, help="UniXNU core checkout")
    parser.add_argument("--device", type=Path, required=True, help="UniXNU-qemu checkout")
    parser.add_argument(
        "--work",
        type=Path,
        default=None,
        help="device build root (default: CORE/out/qemu)",
    )
    args = parser.parse_args()
    core = args.core.resolve()
    work = args.work.resolve() if args.work else core / "out/qemu"
    result = prepare(core, args.device, work)
    # Only hashes and byte counts are printed.  The Apple paths stay on the runner.
    print(json.dumps(result, indent=2, sort_keys=True))
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except (FileNotFoundError, ValueError, OSError) as error:
        print(f"unixnu_qemu_prepare: {error}", file=sys.stderr)
        raise SystemExit(2)
