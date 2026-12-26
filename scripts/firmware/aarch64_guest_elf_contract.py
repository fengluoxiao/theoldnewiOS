#!/usr/bin/env python3
"""Build and inspect the authored AArch64 ROM as a loadable ELF64 image.

This never launches a guest or QEMU. It only creates a freestanding AArch64
ELF with an explicit 0x40000000 entry/RAM contract for the future host bridge.
"""
from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path
import platform
import shutil
import struct
import subprocess

ROOT = Path(__file__).resolve().parents[2]
FIXTURE = ROOT / "tests/firmware-arm64-guest.S"
LINKER = ROOT / "tests/firmware-arm64-guest.ld"
EM_AARCH64 = 183
PT_LOAD = 1

def sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()

def run(args: list[str], cwd: Path) -> str:
    result = subprocess.run([str(item) for item in args], cwd=cwd,
                            capture_output=True, text=True, check=False)
    if result.returncode:
        raise RuntimeError("command failed: " + " ".join(map(str, args)) +
                           "\n" + result.stderr[-4000:])
    return result.stdout


def find_lld(compiler: str) -> str:
    """Find the LLVM ELF linker to invoke directly for the freestanding guest."""
    # Keep the command's basename intact. Homebrew exposes ld.lld through a
    # symlink to the generic `lld` binary, whose linker mode is selected from
    # argv[0]. Calling the resolved target as `lld` does not select ELF mode.
    name = "ld.lld.exe" if platform.system() == "Windows" else "ld.lld"
    adjacent = Path(shutil.which(compiler) or compiler).absolute().with_name(name)
    if adjacent.is_file():
        return str(adjacent)
    found = shutil.which(name)
    if found:
        return str(Path(found).absolute())
    raise RuntimeError(
        "ld.lld is required for the freestanding AArch64 guest; "
        "install lld or expose ld.lld on PATH")

def inspect_elf(path: Path) -> dict:
    data = path.read_bytes()
    if data[:4] != b"\x7fELF" or data[4:7] != bytes((2, 1, 1)):
        raise RuntimeError("guest image is not ELF64 little-endian")
    if struct.unpack_from("<H", data, 18)[0] != EM_AARCH64:
        raise RuntimeError("guest image is not EM_AARCH64")
    entry = struct.unpack_from("<Q", data, 24)[0]
    phoff = struct.unpack_from("<Q", data, 32)[0]
    phentsize, phnum = struct.unpack_from("<HH", data, 54)
    if phentsize < 56 or phoff + phentsize * phnum > len(data):
        raise RuntimeError("invalid program-header table")
    loads = []
    for index in range(phnum):
        ph = data[phoff + index * phentsize:phoff + (index + 1) * phentsize]
        if struct.unpack_from("<I", ph, 0)[0] != PT_LOAD:
            continue
        loads.append({
            "vaddr": struct.unpack_from("<Q", ph, 16)[0],
            "filesz": struct.unpack_from("<Q", ph, 32)[0],
            "memsz": struct.unpack_from("<Q", ph, 40)[0],
            "flags": struct.unpack_from("<I", ph, 4)[0],
        })
    if not loads or not any(item["vaddr"] <= entry < item["vaddr"] + item["memsz"] for item in loads):
        raise RuntimeError("entry is not inside a PT_LOAD segment")
    if entry != 0x40000000:
        raise RuntimeError("guest entry does not match RAM_BASE 0x40000000")
    if not any(item["vaddr"] <= 0x40000000 < item["vaddr"] + item["memsz"] for item in loads):
        raise RuntimeError("RAM_BASE is not covered by a PT_LOAD segment")
    return {"class": "ELF64", "machine": "EM_AARCH64", "entry": entry,
            "load_segments": loads, "sha256": sha(path), "size": path.stat().st_size}

def build(output: Path, compiler: str | None = None, *,
          fixture: Path = FIXTURE, linker_script: Path = LINKER) -> dict:
    if platform.system() not in ("Windows", "Darwin"):
        raise RuntimeError("AArch64 ROM contract is restricted to Windows/macOS; no Linux/WSL")
    compiler = compiler or shutil.which("clang")
    if not compiler:
        raise RuntimeError("clang is required on the Xcode27 runner")
    output = output.resolve()
    output.mkdir(parents=True, exist_ok=True)
    obj = output / f"{fixture.stem}.o"
    elf = output / f"{fixture.stem}.elf"
    linker = find_lld(compiler)
    compile_command = [compiler, "--target=aarch64-none-eabi", "-c",
                       "-x", "assembler-with-cpp", str(fixture), "-o", str(obj)]
    run(compile_command, output)
    link_command = [linker, "-T", str(linker_script), "--build-id=none",
                    str(obj), "-o", str(elf)]
    run(link_command, output)
    report = {
        "schema": 1,
        "scope": "authored AArch64 ELF64 link and PT_LOAD contract; no QEMU/guest execution",
        "fixture": {"path": str(fixture), "sha256": sha(fixture)},
        "linker_script": {"path": str(linker_script), "sha256": sha(linker_script)},
        "compile_command": list(map(str, compile_command)),
        "link_command": list(map(str, link_command)),
        "linker": {"path": linker, "sha256": sha(Path(linker))},
        "object_sha256": sha(obj),
        "elf": inspect_elf(elf),
        "guest_execution": False,
        "next_boundary": ("execute this full-system ELF through the embedded AArch64 QEMU in an iOS 27 Simulator and verify the guest input ring"
                          if fixture == FIXTURE else "execute this authored ELF with its fixture runner"),
    }
    (output / "aarch64-guest-elf-contract.json").write_text(
        json.dumps(report, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    return report

if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, default=Path("build/aarch64-guest-elf-contract"))
    parser.add_argument("--compiler")
    args = parser.parse_args()
    print(json.dumps(build(args.output, args.compiler), indent=2, sort_keys=True))
