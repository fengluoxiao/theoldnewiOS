"""Synthetic iPadOS ZIP members for the native HTTP Range contract harness."""
from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path
import plistlib
import struct
import sys
import zipfile

root = Path(sys.argv[1])
root.mkdir(parents=True, exist_ok=True)

def aea_fixture(payload: bytes) -> bytes:
    entries = []
    for key, value in {
        "com.apple.wkms.fcs-key-url": b"https://wkms-public.apple.com/fcs-keys/fixture.pem",
        "com.apple.wkms.fcs-response": b'{"enc-request":"fixture","wrapped-key":"fixture"}',
    }.items():
        raw = key.encode() + b"\0" + value
        entries.append(struct.pack("<I", len(raw) + 4) + raw)
    auth = b"".join(entries)
    return b"AEA1" + struct.pack("<I", 1) + struct.pack("<I", len(auth)) + auth + payload

components = {
    "KernelCache": os.urandom(400_321),
    "DeviceTree": b"device-tree-fixture" * 211,
    "StaticTrustCache": b"static-trust-cache-fixture" * 177,
    "Cryptex1,SystemTrustCache": b"system-trust-cache-fixture" * 197,
    "OS": aea_fixture(os.urandom(9_117)),
    "Cryptex1,SystemOS": aea_fixture(os.urandom(8_931)),
}
paths = {key: f"Firmware/{key.replace(',', '-')}.im4p" for key in components}
manifest = {
    "ProductVersion": "17.7.11",
    "ProductBuildVersion": "21H461",
    "SupportedProductTypes": ["iPad7,1", "iPad7,2"],
    "BuildIdentities": [
        {
            "Info": {
                "DeviceClass": "j120ap",
                "RestoreBehavior": "Erase",
                "Variant": "Customer Erase Install (IPSW)",
            },
            "Manifest": {key: {"Info": {"Path": paths[key]}} for key in components},
        },
        {
            "Info": {
                "DeviceClass": "j120ap",
                "RestoreBehavior": "Erase",
                "Variant": "Recovery Customer Install",
            },
            "Manifest": {},
        },
    ],
}
archive = root / "modern-range-fixture.ipsw"
with zipfile.ZipFile(archive, "w") as packed:
    packed.writestr("BuildManifest.plist", plistlib.dumps(manifest), compress_type=zipfile.ZIP_DEFLATED)
    for index, (key, value) in enumerate(components.items()):
        packed.writestr(
            paths[key],
            value,
            compress_type=zipfile.ZIP_STORED if index % 2 == 0 else zipfile.ZIP_DEFLATED,
        )
# Make the small synthetic archive exercise both ZIP64 structures without
# allocating a multi-gigabyte test file. The BuildManifest central-directory
# entry carries ZIP64 size/offset fields, and the archive has ZIP64 EOCD and
# locator records. Component bytes remain unchanged and use stored/deflate.
original = archive.read_bytes()
eocd = original.rfind(b"PK\x05\x06")
if eocd < 0 or eocd + 22 > len(original):
    raise RuntimeError("python zipfile did not write a valid fixture EOCD")
count = struct.unpack_from("<H", original, eocd + 10)[0]
cd_size, cd_offset = struct.unpack_from("<II", original, eocd + 12)
comment_length = struct.unpack_from("<H", original, eocd + 20)[0]
if cd_offset + cd_size != eocd or eocd + 22 + comment_length != len(original):
    raise RuntimeError("unexpected fixture ZIP layout")
comment = original[eocd + 22:]
central = original[cd_offset:eocd]
rewritten = bytearray()
at = 0
manifest_zip64 = False
while at < len(central):
    if central[at:at + 4] != b"PK\x01\x02" or at + 46 > len(central):
        raise RuntimeError("malformed synthetic central directory")
    name_length, extra_length, entry_comment_length = struct.unpack_from("<HHH", central, at + 28)
    record_length = 46 + name_length + extra_length + entry_comment_length
    record = central[at:at + record_length]
    if len(record) != record_length:
        raise RuntimeError("truncated synthetic central directory record")
    name = record[46:46 + name_length]
    if name == b"BuildManifest.plist":
        fixed = bytearray(record[:46])
        compressed = struct.unpack_from("<I", fixed, 20)[0]
        uncompressed = struct.unpack_from("<I", fixed, 24)[0]
        local_offset = struct.unpack_from("<I", fixed, 42)[0]
        # ZIP64 extra values are ordered by the sentinel fields in the fixed
        # header: uncompressed size, compressed size, then local header offset.
        zip64_extra = struct.pack("<HHQQQ", 1, 24, uncompressed, compressed, local_offset)
        struct.pack_into("<I", fixed, 20, 0xFFFFFFFF)
        struct.pack_into("<I", fixed, 24, 0xFFFFFFFF)
        struct.pack_into("<I", fixed, 42, 0xFFFFFFFF)
        struct.pack_into("<H", fixed, 30, extra_length + len(zip64_extra))
        record = bytes(fixed) + record[46:46 + name_length] + record[46 + name_length:46 + name_length + extra_length] + zip64_extra + record[46 + name_length + extra_length:]
        manifest_zip64 = True
    rewritten += record
    at += record_length
if at != len(central) or not manifest_zip64:
    raise RuntimeError("failed to add ZIP64 BuildManifest member fields")
zip64_offset = cd_offset + len(rewritten)
zip64_eocd = struct.pack("<IQHHIIQQQQ", 0x06064B50, 44, 45, 45, 0, 0, count, count, len(rewritten), cd_offset)
zip64_locator = struct.pack("<IIQI", 0x07064B50, 0, zip64_offset, 1)
classic_eocd = struct.pack("<IHHHHIIH", 0x06054B50, 0, 0, 0xFFFF, 0xFFFF, 0xFFFFFFFF, 0xFFFFFFFF, len(comment)) + comment
archive.write_bytes(original[:cd_offset] + bytes(rewritten) + zip64_eocd + zip64_locator + classic_eocd)
with zipfile.ZipFile(archive) as check:
    if check.testzip() is not None or check.read("BuildManifest.plist") != plistlib.dumps(manifest):
        raise RuntimeError("rewritten ZIP64 fixture is unreadable")
report = {
    "archive": str(archive),
    "components": {key: {"path": paths[key], "sha256": hashlib.sha256(value).hexdigest()}
                   for key, value in components.items()},
    "product": "iPad7,1",
    "board": "j120ap",
    "version": "17.7.11",
    "build": "21H461",
    "zip64_member": "BuildManifest.plist",
}
(root / "fixture.json").write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
print("Prepared selective IPSW Range ZIP fixture with stored/deflate entries and competing recovery identity.")
