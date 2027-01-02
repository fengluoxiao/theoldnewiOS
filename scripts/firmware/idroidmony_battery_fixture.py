import argparse
import gzip
import os
from pathlib import Path
import shutil
import struct
import subprocess
import tempfile


ROOT = Path(__file__).resolve().parents[2]
PROBE_SOURCE = ROOT / "scripts/firmware/idroidmony_linux_battery_probe.c"
MAX_INIT_BYTES = 2 * 1024 * 1024


def check_static_arm64_image(image: bytes) -> None:
    if not 64 <= len(image) <= MAX_INIT_BYTES or image[:6] != b"\x7fELF\x02\x01":
        raise ValueError("expected a bounded ELF64 little-endian battery fixture")
    file_type, architecture = struct.unpack_from("<HH", image, 16)
    program_offset = struct.unpack_from("<Q", image, 32)[0]
    entry_size, entry_count = struct.unpack_from("<HH", image, 54)
    if (file_type, architecture) != (2, 183) or entry_size != 56 or not entry_count or \
            program_offset + entry_size * entry_count > len(image):
        raise ValueError("expected an AArch64 executable with valid program headers")
    types = {struct.unpack_from("<I", image, program_offset + index * entry_size)[0]
             for index in range(entry_count)}
    if 1 not in types or 2 in types or 3 in types:
        raise ValueError("expected static AArch64 ELF (no dynamic or interpreter segment)")


def compile_init(zig: str, output: Path) -> None:
    subprocess.run([
        zig, "cc", "-target", "aarch64-linux-musl", "-static", "-O2",
        "-std=c11", "-Wall", "-Wextra", "-Werror", "-s",
        "-I", str(ROOT / "firmware/ios"), str(PROBE_SOURCE), "-o", str(output),
    ], check=True, timeout=180)


def build_archive(image: bytes) -> bytes:
    check_static_arm64_image(image)
    entries = [
        ("dev", 0o40755, b""), ("run", 0o40755, b""), ("sys", 0o40755, b""),
        ("init", 0o100755, image), ("TRAILER!!!", 0, b""),
    ]
    result = bytearray()
    for inode, (name, mode, data) in enumerate(entries, start=1):
        encoded_name = name.encode("ascii") + b"\0"
        namesize = len(encoded_name)
        fields = (inode, mode, 0, 0, 1, 0, len(data), 0, 0, 0, 0, namesize, 0)
        result.extend(b"070701" + "".join(f"{field:08x}" for field in fields).encode("ascii"))
        result.extend(encoded_name)
        result.extend(b"\0" * (-len(result) % 4))
        result.extend(data)
        result.extend(b"\0" * (-len(result) % 4))
    return gzip.compress(result, mtime=0)


def main() -> None:
    parser = argparse.ArgumentParser(description="Build an independent Linux-only battery ABI fixture.")
    parser.add_argument("output", type=Path, help="new standalone gzip-newc initramfs")
    parser.add_argument("--zig", default=os.environ.get("ZIG") or shutil.which("zig"))
    args = parser.parse_args()
    if not args.zig:
        parser.error("Zig executable not found; use --zig or the ZIG environment variable")
    if args.output.exists():
        parser.error(f"output already exists: {args.output}")
    try:
        with tempfile.TemporaryDirectory(prefix="onf-linux-battery-") as temporary:
            init = Path(temporary) / "init"
            compile_init(args.zig, init)
            archive = build_archive(init.read_bytes())
        with args.output.open("xb") as file:
            file.write(archive)
    except (OSError, ValueError, subprocess.SubprocessError) as error:
        parser.exit(1, f"battery fixture: {error}\n")


if __name__ == "__main__":
    main()
