#!/usr/bin/env python3
"""Preflight local Andarium device inputs; optionally stage an unsigned bundle payload.

Obtain the expected manifest from a separate review of the exact source build,
original Android release and corresponding source/notices; this tool does not
generate an approval manifest from the input it is about to verify. The JSON is
{schema:1, source_commit:PIN, android_release:RELEASE, files:{bundlePath:sha256}}.
Bundle paths are relative to the intermediate payload root. Use the README build
plan (--build-plan) to produce SDK 27 device XCFramework slices from local inputs.
No operation here signs, installs, launches a guest or edits the IPA builder.
"""

import argparse
import hashlib
import json
import os
import platform
import plistlib
import re
import shutil
import stat
import subprocess
import tempfile
from contextlib import nullcontext
from pathlib import Path, PurePosixPath
from xml.parsers.expat import ExpatError

from andarium_macho import MAX_METADATA_BYTES, inspect_framework

SOURCE_COMMIT = "68f954512524ad797966eaffb8b9eb6517384f74"
ANDROID_RELEASE = "20261214-los24-r39"
ANDROID_FAMILY = "lineage-24-mainline-6.18-4k"
KERNEL_RELEASE = "20261213-k61867r2-android-arm64"
KERNEL_TREE = "726c04beda7431546f3c2210c1a6c351e7fc1747"
# From the pinned metadata/accepted-release.env. It records accessory metadata,
# not the authorization to load an alternate ramdisk.
ANDROID_ROOT_RECORD_SHA256 = "82303b2226c75772bd8c8c89e1c248a8f0b76a9ccbb6d7905d9ba0957e859389"
RUNTIME = "KRuntime_Android_6_18_4K"
AOT = "UmlArm64Aot"
BASE_FRAMEWORKS = (RUNTIME, "MesaEGL", "MesaGallium", "KosmicKrisp")
SYSTEM = "andarium-system"
NOTICES = "Licenses/Andarium"
SYSTEM_INVENTORY = {
    "boot/kernel-command-line.txt": ("kernel-command-line", "utf8-text"),
    "guest/partition-layout.json": ("partition-layout", "json"),
    "guest/system.img": ("system-disk", "raw-gpt-read-only"),
}
SYSTEM_FILES = ("release-manifest.json", *SYSTEM_INVENTORY)
NOTICE_FILES = {"COPYING", "SOURCE-OFFER.md", "THIRD-PARTY-NOTICES.md"}
RECEIPT = "AndariumStageReceipt.json"
SAFE_PART = re.compile(r"[A-Za-z0-9._+-]+\Z")
SHA = re.compile(r"[0-9a-f]{64}\Z")
METADATA_LIMIT = 8 << 20


def fail(message: str):
    raise ValueError(message)


def unique_json_pairs(pairs):
    obj = {}
    for key, value in pairs:
        if key in obj:
            fail(f"duplicate JSON field: {key}")
        obj[key] = value
    return obj


def checked_stat(path: Path, *, directory: bool = False):
    result = path.lstat()
    wanted = stat.S_ISDIR if directory else stat.S_ISREG
    if not wanted(result.st_mode) or getattr(result, "st_file_attributes", 0) & 0x400:
        fail(f"expected a plain {'directory' if directory else 'file'}: {path}")
    if not directory and result.st_nlink != 1:
        fail(f"hard-linked input file: {path}")
    return result


def bounded(path: Path) -> bytes:
    if checked_stat(path).st_size > METADATA_LIMIT:
        fail(f"metadata exceeds size bound: {path}")
    with path.open("rb") as stream:
        value = stream.read(METADATA_LIMIT + 1)
    if len(value) > METADATA_LIMIT:
        fail(f"metadata exceeds size bound: {path}")
    return value


def read_json(data: bytes, name: str) -> dict:
    value = json.loads(data, object_pairs_hook=unique_json_pairs)
    if not isinstance(value, dict):
        fail(f"expected a JSON object: {name}")
    return value


def read_plist(data: bytes, name: str) -> dict:
    try:
        value = plistlib.loads(data)
    except (ExpatError, plistlib.InvalidFileException, ValueError) as error:
        raise ValueError(f"invalid property list in {name}: {error}") from error
    if not isinstance(value, dict):
        fail(f"expected a property list dictionary: {name}")
    return value


def child(root: Path, relative: str, *, directory: bool = False) -> Path:
    path = PurePosixPath(relative)
    if relative != path.as_posix() or not path.parts or any(
        part in (".", "..") or not SAFE_PART.fullmatch(part) for part in path.parts
    ):
        fail(f"unsafe relative path: {relative}")
    checked_stat(root, directory=True)
    for index, part in enumerate(path.parts):
        root /= part
        checked_stat(root, directory=directory or index != len(path.parts) - 1)
    return root


def expected_inputs(path: Path) -> tuple[dict, str]:
    content = bounded(path)
    obj = json.loads(content, object_pairs_hook=unique_json_pairs)
    pin = {"schema": 1, "source_commit": SOURCE_COMMIT, "android_release": ANDROID_RELEASE}
    if not isinstance(obj, dict) or set(obj) != {*pin, "files"} or type(obj.get("schema")) is not int or any(
        obj.get(key) != value for key, value in pin.items()
    ):
        fail("expected manifest does not identify the supported source and Android release")
    files = obj["files"]
    if not isinstance(files, dict) or not files or len(files) > 1024 or any(
        not isinstance(digest, str) or not SHA.fullmatch(digest) for digest in files.values()
    ):
        fail("expected manifest must contain complete bundle paths with SHA-256 digests")
    return files, hashlib.sha256(content).hexdigest()


def framework_slice(root: Path, name: str) -> Path:
    outer = child(root, f"{name}.xcframework", directory=True)
    info_path = child(outer, "Info.plist")
    info = read_plist(bounded(info_path), str(info_path))
    rows = info.get("AvailableLibraries", [])
    if not isinstance(rows, list) or not all(isinstance(row, dict) for row in rows):
        fail(f"invalid XCFramework slice list: {name}")
    device = [row for row in rows if row.get("SupportedPlatform") == "ios" and "SupportedPlatformVariant" not in row]
    if len(device) != 1:
        fail(f"expected exactly one iPhoneOS device slice: {name}")
    row = device[0]
    if row.get("SupportedArchitectures") != ["arm64"] or row.get("LibraryPath") != f"{name}.framework" or row.get("LibraryIdentifier") != "ios-arm64":
        fail(f"expected the iOS ARM64 device framework: {name}")
    return child(outer, f"ios-arm64/{name}.framework", directory=True)


def is_system_library(load: str) -> bool:
    # Apple's shared-cache system libraries; never accept an absolute vendor,
    # build-host, Documents, or other application path.
    return ".." not in load.split("/") and bool(re.fullmatch(
        r"(?:/usr/lib/(?:[A-Za-z0-9_+./-]+/)?[A-Za-z0-9_+.-]+\.dylib|"
        r"/System/Library/Frameworks/[A-Za-z0-9_+./-]+\.framework/[A-Za-z0-9_+./-]+)", load
    ))


def framework_key(name: str) -> str:
    return f"Frameworks/{name}.framework/{name}"


def framework_files(root: Path, name: str, inputs: dict) -> None:
    directory = framework_slice(root, name)
    # Flats are the device-framework form produced by the pinned Apple build.
    # Headers, module maps, and the previous code signature's resource seal
    # are not included in the eventual application payload.
    allowed = {name, "Info.plist", "PrivacyInfo.xcprivacy"}
    ignored = {"Headers", "Modules", "_CodeSignature"}
    seen = {entry.name for entry in directory.iterdir()}
    if not allowed <= seen or seen - allowed - ignored:
        fail(f"framework resources differ from the supported layout: {name}")
    for entry in sorted(allowed):
        inputs[f"Frameworks/{name}.framework/{entry}"] = child(directory, entry)


def check_image(files: dict, expected: dict) -> None:
    image = {key: files[f"{SYSTEM}/{key}"] for key in SYSTEM_FILES}
    manifest = read_json(image["release-manifest.json"][1], "release-manifest.json")
    android, kernel = manifest.get("android"), manifest.get("kernel")
    if (manifest.get("schema_version"), manifest.get("acceptance"), manifest.get("release_id"),
        manifest.get("product_family")) != (8, "accepted", ANDROID_RELEASE, ANDROID_FAMILY) or not isinstance(android, dict) or not isinstance(kernel, dict):
        fail("Android image does not declare the pinned accepted r39 release")
    if (android.get("major") != 17 or android.get("build_variant") != "user" or
        kernel.get("page_size") != 4096 or kernel.get("release") != "6.18.67-gc7cdb70f3102" or
        kernel.get("final_tree") != KERNEL_TREE or kernel.get("abi_version") != 30 or
        kernel.get("abi_fingerprint") != "0xaa85df28ff16d6b5"):
        fail("Android image is not the expected 4 KiB Android 17 user release")
    # Keep the original manifest byte-for-byte, including the accepted r39
    # metadata for optional accessories. The payload allowlist does not include
    # any accessory file, so these metadata cannot select an alternate ramdisk.
    root = manifest.get("root")
    if not isinstance(root, dict) or hashlib.sha256(json.dumps(
        root, sort_keys=True, separators=(",", ":"), ensure_ascii=True,
    ).encode("ascii")).hexdigest() != ANDROID_ROOT_RECORD_SHA256:
        fail("Android manifest differs from the accepted r39 accessory record")
    rows = manifest.get("inventory")
    if not isinstance(rows, list) or any(not isinstance(row, dict) or not isinstance(row.get("path"), str) for row in rows):
        fail("invalid Android release inventory")
    inventory = {row["path"]: row for row in rows}
    if len(inventory) != len(rows):
        fail("ambiguous Android release inventory")
    for relative, expected_inventory in SYSTEM_INVENTORY.items():
        entry = inventory.get(relative, {})
        size = image[relative][0]
        if (type(entry.get("size")) is not int or entry["size"] != size or size == 0 or
            (entry.get("role"), entry.get("format")) != expected_inventory):
            fail(f"Android release inventory does not bind {relative}")
    if not image["boot/kernel-command-line.txt"][1].decode("utf-8").strip():
        fail("Android kernel command line is empty")
    layout = read_json(image["guest/partition-layout.json"][1], "guest/partition-layout.json")
    disk = layout.get("system_disk")
    if layout.get("schema_version") != 2 or layout.get("sector_size") != 512 or not isinstance(disk, dict) or (
        disk.get("sha256") != expected[f"{SYSTEM}/guest/system.img"] or
        disk.get("size_bytes") != image["guest/system.img"][0]
    ):
        fail("Android partition layout does not bind the system disk")


def xcode_27() -> dict:
    if platform.system() != "Darwin":
        fail("native staging requires Xcode 27 on macOS; preflight remains available offline")
    xcode = subprocess.check_output(["xcodebuild", "-version"], text=True, timeout=30).strip()
    sdk = subprocess.check_output(["xcrun", "--sdk", "iphoneos", "--show-sdk-version"], text=True, timeout=30).strip()
    if not re.match(r"^Xcode 27(?:\.\d+)*(?:\s|$)", xcode) or not re.fullmatch(r"27(?:\.\d+)*", sdk):
        fail("selected Xcode and iphoneos SDK must both be major version 27")
    return {"xcode": xcode, "iphoneos_sdk": sdk}


def verify_frameworks(metadata: dict, names: tuple[str, ...]) -> dict:
    binaries = {}
    for name in names:
        prefix = f"Frameworks/{name}.framework/"
        info = read_plist(metadata[prefix + "Info.plist"][1], prefix + "Info.plist")
        if info.get("CFBundleExecutable") != name or info.get("CFBundlePackageType") != "FMWK":
            fail(f"framework Info.plist does not describe the expected executable: {name}")
        read_plist(metadata[prefix + "PrivacyInfo.xcprivacy"][1], prefix + "PrivacyInfo.xcprivacy")
        binary = inspect_framework(metadata[framework_key(name)][1], name)
        if binary["install_name"] != f"@rpath/{name}.framework/{name}":
            fail(f"unexpected framework install name: {name}")
        if any(value not in {"@loader_path/..", "@executable_path/Frameworks"} for value in binary["rpaths"]):
            fail(f"framework includes an unsupported runpath: {name}")
        if name == RUNTIME and binary["rpaths"] != ["@loader_path/.."]:
            fail("Android runtime is missing the upstream sibling-framework runpath")
        binaries[name] = binary
    closure = {binary["install_name"] for binary in binaries.values()}
    aot_load = f"@rpath/{AOT}.framework/{AOT}"
    if (aot_load in binaries[RUNTIME]["loads"]) != (AOT in binaries):
        fail("the expected AOT file set does not match the Android runtime's dependency")
    for name, binary in binaries.items():
        if len(binary["loads"]) != len(set(binary["loads"])) or len(binary["rpaths"]) != len(set(binary["rpaths"])):
            fail(f"framework repeats a dyld dependency or runpath: {name}")
        for load in binary["loads"]:
            if load == binary["install_name"] or (load not in closure and not is_system_library(load)):
                fail(f"unbound framework dependency in {name}: {load}")
    return binaries


def read_payload(files: dict, expected: dict, names: tuple[str, ...], destination: Path | None) -> dict:
    executables = {framework_key(name) for name in names}
    observed = {}
    system_disk = f"{SYSTEM}/guest/system.img"
    for name, source in sorted(files.items(), key=lambda item: (item[0] == system_disk, item[0])):
        original_stat = checked_stat(source)
        digest = hashlib.sha256()
        metadata = bytearray()
        chunk_size = 4 << 20
        binary = name in executables
        disk = name == system_disk
        capture_limit = 0 if disk else MAX_METADATA_BYTES if binary else METADATA_LIMIT
        target = destination / name if destination is not None else None
        if target is not None:
            target.parent.mkdir(parents=True, exist_ok=True)
        with source.open("rb") as stream:
            opened_stat = os.fstat(stream.fileno())
            if (not stat.S_ISREG(opened_stat.st_mode) or opened_stat.st_nlink != 1 or
                (opened_stat.st_dev, opened_stat.st_ino) != (original_stat.st_dev, original_stat.st_ino)):
                fail(f"input changed before it could be read: {name}")
            count = 0
            with (target.open("xb") if target is not None else nullcontext()) as out:
                for block in iter(lambda: stream.read(chunk_size), b""):
                    count += len(block)
                    if not (disk or binary) and count > capture_limit:
                        fail(f"metadata exceeds size bound: {name}")
                    digest.update(block)
                    if len(metadata) < capture_limit:
                        metadata.extend(block[:capture_limit - len(metadata)])
                    if out is not None:
                        out.write(block)
        if digest.hexdigest() != expected[name]:
            fail(f"SHA-256 mismatch: {name}")
        if target is not None and binary:
            target.chmod(0o755)
        observed[name] = (count, bytes(metadata))
    return observed


def verify_and_stage(xcframeworks: Path, system: Path, notices: Path, manifest: Path, output: Path | None = None):
    expected, expected_digest = expected_inputs(manifest)
    files = {}
    names = BASE_FRAMEWORKS + ((AOT,) if framework_key(AOT) in expected else ())
    for name in names:
        framework_files(xcframeworks, name, files)
    for relative in SYSTEM_FILES:
        files[f"{SYSTEM}/{relative}"] = child(system, relative)
    for name in sorted(NOTICE_FILES):
        files[f"{NOTICES}/{name}"] = child(notices, name)
    if set(expected) != set(files):
        fail(f"expected manifest file set differs (missing={sorted(set(files)-set(expected))}, extra={sorted(set(expected)-set(files))})")
    report = {"schema": 1, "source_commit": SOURCE_COMMIT, "android_release": ANDROID_RELEASE,
              "expected_manifest_sha256": expected_digest, "files": expected,
              "root_payload_embedded": False, "writable_guest_disk_embedded": False,
              "android_boot_verified": False, "ios_boot_verified": False,
              "device_signature_verified": False, "distribution_rights_verified": False}

    def scan(destination: Path | None):
        observed = read_payload(files, expected, names, destination)
        for name in sorted(NOTICE_FILES):
            if not observed[f"{NOTICES}/{name}"][1].strip():
                fail(f"empty corresponding-source notice: {name}")
        check_image(observed, expected)
        report["frameworks"] = verify_frameworks(observed, names)

    if output is None:
        scan(None)
        return {**report, "state": "preflight-only", "toolchain": None}
    toolchain = xcode_27()
    parent = output.parent.resolve(strict=True)
    if not parent.is_dir() or output.name in ("", ".", "..") or os.path.lexists(output):
        fail("stage destination must be a new directory in an existing parent")
    output = parent / output.name
    if any(output.is_relative_to(path.resolve(strict=True)) for path in (xcframeworks, system, notices)):
        fail("stage destination may not be inside an input directory")
    if sum(checked_stat(path).st_size for path in files.values()) + (16 << 20) > shutil.disk_usage(parent).free:
        fail("insufficient space to stage the Android inputs")
    report.update(state="unsigned-staging-only", toolchain=toolchain)
    # Publish only a complete output. Cleanup is constrained by TemporaryDirectory
    # to the freshly created private subdirectory of the explicit destination.
    with tempfile.TemporaryDirectory(prefix="andarium-stage-", dir=parent) as temporary:
        payload = Path(temporary) / "payload"
        payload.mkdir()
        scan(payload)
        (payload / RECEIPT).write_text(json.dumps(report, indent=2, sort_keys=True) + "\n", encoding="utf-8")
        if os.path.lexists(output):
            fail("stage destination already exists")
        payload.rename(output)
    return report


BUILD_PLAN = f"""Pin upstream source: {SOURCE_COMMIT}
Prepare authorized local dependencies for Xcode 27 and its Metal toolchain:
  dependencies/build-apple-gpu.sh --platform ios
  dependencies/build-ios-network.sh --platform ios
Provide the published {KERNEL_RELEASE} artifact under .build/kernel/artifacts/.
Use android/lineage-24/tools/install-release.py --source <verified-r39-dir>
  --aot-artifact <verified-r39-aot-dir>
to verify and install the original {ANDROID_RELEASE} input and its matching,
archive-accepted AOT artifact. Then on the Mac:
  cmake --preset kernarium-ios-device-android
  cmake --build --preset kernarium-ios-device-android
  Kernarium/scripts/package-ios-frameworks.sh --sdk device --runtimes android
Pass .build/kernarium-xcframeworks and the installed release directory here with
independent expected file hashes and corresponding-source/license materials.
Review licensing, then use the app owner's ordinary signing path separately.
"""


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--build-plan", action="store_true", help="print the native producer plan without executing it")
    parser.add_argument("--xcframeworks", type=Path, help="local upstream device XCFramework output")
    parser.add_argument("--system", type=Path, help="local accepted/staged Android system directory")
    parser.add_argument("--notices", type=Path, help="local COPYING, SOURCE-OFFER.md and THIRD-PARTY-NOTICES.md")
    parser.add_argument("--expected-manifest", type=Path, help="independent approved hashes for every stage file")
    parser.add_argument("--stage", metavar="NEW_DIRECTORY", type=Path, help="write an unsigned payload on macOS/Xcode 27")
    args = parser.parse_args(argv)
    inputs = (args.xcframeworks, args.system, args.notices, args.expected_manifest)
    if args.build_plan:
        if any(inputs) or args.stage is not None:
            parser.error("--build-plan does not accept staging inputs")
        print(BUILD_PLAN, end="")
        return 0
    if not all(inputs):
        parser.error("--xcframeworks, --system, --notices and --expected-manifest are required")
    try:
        print(json.dumps(verify_and_stage(*inputs, output=args.stage), indent=2, sort_keys=True))
        return 0
    except (OSError, ValueError, UnicodeError, plistlib.InvalidFileException, subprocess.SubprocessError) as error:
        parser.exit(1, f"Andarium staging refused: {error}\n")


if __name__ == "__main__":
    raise SystemExit(main())
