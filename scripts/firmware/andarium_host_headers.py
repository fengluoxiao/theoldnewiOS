#!/usr/bin/env python3
"""Fetch only the locked dependency headers for the Xcode iPhoneOS compile check."""

import argparse
import hashlib
import io
import json
import tarfile
import urllib.request
from pathlib import Path


ROOT = Path(__file__).resolve().parents[2]
QEMU_SOURCE = "https://github.com/blake-lucas/qemu-ios.git"
QEMU_COMMIT = "caccc2bd009c066718695ef20ac83e3541c45fcb"
QEMU_HEADERS = {
    "contrib/ios-app/qemu-ios-ui.h": "b53c3e428ebb8ea16e73e657ced462ed3343b6665db93a76091015bab000a21f",
    "contrib/macos-app/qemu-macos-extras.h": "16ec52ef2c6a9eb81942727ca8d649abd93e38479612e1ce5a08d2607ff53c23",
}
MINIZ_VERSION = "3.1.0"
MINIZ_URL = f"https://codeload.github.com/richgel999/miniz/tar.gz/refs/tags/{MINIZ_VERSION}"
MINIZ_HEADERS = ("miniz.h", "miniz_common.h", "miniz_tdef.h", "miniz_tinfl.h", "miniz_zip.h")
MAX_HEADER_BYTES = 64 * 1024


def fetch(url: str, expected: str, limit: int) -> bytes:
    request = urllib.request.Request(url, headers={"User-Agent": "OldNewiOS-host-check"})
    with urllib.request.urlopen(request, timeout=20) as response:
        data = response.read(limit + 1)
    if len(data) > limit or hashlib.sha256(data).hexdigest() != expected:
        raise ValueError(f"Locked source digest or size mismatch: {url}")
    return data


def stage_headers(output: Path) -> None:
    qemu = json.loads((ROOT / "firmware/sources.json").read_text(encoding="utf-8"))["qemu"]
    miniz = json.loads((ROOT / "firmware/dependencies.json").read_text(encoding="utf-8"))["sources"]["miniz"]
    if (qemu["repository"], qemu["commit"]) != (QEMU_SOURCE, QEMU_COMMIT):
        raise ValueError("Recheck the host header hashes against the new production QEMU pin")
    if (miniz["version"], miniz["url"]) != (MINIZ_VERSION, MINIZ_URL):
        raise ValueError("Recheck the host header list against the new production miniz pin")

    raw_qemu = f"https://raw.githubusercontent.com/blake-lucas/qemu-ios/{QEMU_COMMIT}"
    files = {Path(name).name: fetch(f"{raw_qemu}/{name}", digest, MAX_HEADER_BYTES)
             for name, digest in QEMU_HEADERS.items()}
    archive = fetch(MINIZ_URL, miniz["sha256"], 2 * 1024 * 1024)
    with tarfile.open(fileobj=io.BytesIO(archive), mode="r:gz") as package:
        for name in MINIZ_HEADERS:
            entry = package.getmember(f"miniz-{MINIZ_VERSION}/{name}")
            if not entry.isfile() or entry.size > MAX_HEADER_BYTES:
                raise ValueError(f"Invalid locked miniz header: {name}")
            with package.extractfile(entry) as stream:
                files[name] = stream.read()
    # Match scripts/firmware/build.py; miniz normally generates this via CMake.
    files["miniz_export.h"] = b"#define MINIZ_EXPORT\n"

    output.mkdir()
    for name, body in files.items():
        (output / name).write_bytes(body)
    print(f"Prepared {len(files)} headers for the iPhoneOS host compile check.")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path, help="new directory for the compiler's include path")
    args = parser.parse_args()
    try:
        stage_headers(args.output)
    except (OSError, ValueError, KeyError, tarfile.TarError) as error:
        parser.exit(1, f"Host headers unavailable: {error}\n")
