#!/usr/bin/env python3
"""Cross-build the headless iDroid GPU host without running the Linux target."""

from __future__ import annotations

import argparse
import hashlib
import io
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile
import zipfile

try:
    import idroid_vgpu_payload as payload
except ModuleNotFoundError:
    from scripts.firmware import idroid_vgpu_payload as payload


ROOT = Path(__file__).resolve().parents[2]
PATCH = Path(__file__).with_name("ikernel-gpu-host-linux.patch").resolve()
IDROID_PIN = json.loads((ROOT / "firmware/sources.json").read_text(encoding="utf-8"))[
    "ios_userspace"]["ikernel"]["commit"]
TARGET = "aarch64-linux-gnu.2.34"
ZIG_VERSION = "0.17.1"
VULKAN_HEADERS_PIN = "6802bb4733b63ed5efd3adb308a6c885ef180ea1"
HOST_SOURCE = "gpu/host/gpu-host.cpp"
PROBE_SOURCE = Path(__file__).with_name("idroid_venus_probe.c").resolve()
REIMS_LIBRARY = "libreims_vgpu.so"
REIMS_INCLUDES = ("crates/reims-vgpu-c/include", "crates/reims-vgpu-graphics/include", "guest/kext/src")
GPU_PATCH_SERIES = ("reims-vgpu", "metal2vulkan")


class BuildError(RuntimeError):
    pass


def command(*args: str | Path) -> bytes:
    rendered = [str(arg) for arg in args]
    result = subprocess.run(rendered, capture_output=True, check=False)
    if result.returncode:
        detail = (result.stderr or result.stdout).decode("utf-8", errors="replace").strip()
        raise BuildError(f"{' '.join(rendered[:5])} failed ({result.returncode}): {detail}")
    return result.stdout


def digest(path: Path) -> str:
    with path.open("rb") as contents:
        return hashlib.file_digest(contents, "sha256").hexdigest()


def digest_header(path: Path) -> str:
    return hashlib.sha256(path.read_bytes().replace(b"\r\n", b"\n")).hexdigest()


def stage_host_source(source: Path, staged: Path) -> tuple[str, str, str, str]:
    pin = command("git", "-C", source, "rev-parse", "HEAD").decode("ascii").strip()
    if pin != IDROID_PIN:
        raise BuildError(f"iDroid checkout must be at {IDROID_PIN}; got {pin}")
    archive = command("git", "-C", source, "archive", "--format=zip", pin,
                      "gpu/host", "gpu/sources.lock", "gpu/patches/reims-vgpu",
                      "gpu/patches/metal2vulkan", "kernel/gpu_link.h")
    with zipfile.ZipFile(io.BytesIO(archive)) as contents:
        contents.extractall(staged)

    command("git", "init", "--quiet", staged)
    changes = command("git", "-C", staged, "apply", "--numstat", PATCH).decode("utf-8").splitlines()
    if len(changes) != 1 or changes[0].split("\t")[2:] != [HOST_SOURCE]:
        raise BuildError("Linux GPU patch must modify only gpu/host/gpu-host.cpp")
    command("git", "-C", staged, "apply", "--check", PATCH)
    command("git", "-C", staged, "apply", PATCH)
    locked = {}
    for line in (staged / "gpu/sources.lock").read_text(encoding="utf-8").splitlines():
        fields = line.split()
        if len(fields) == 3 and fields[0] in GPU_PATCH_SERIES:
            locked[fields[0]] = fields[2]
    if set(locked) != set(GPU_PATCH_SERIES):
        raise BuildError("missing pinned Reims or metal2vulkan revision in gpu/sources.lock")
    patch_digests = {name: patch_series_digest(staged / "gpu/patches" / name)
                     for name in GPU_PATCH_SERIES}
    return locked["reims-vgpu"], locked["metal2vulkan"], patch_digests["reims-vgpu"], \
        patch_digests["metal2vulkan"]


def patch_series_digest(directory: Path) -> str:
    series_path = directory / "series"
    series = series_path.read_text(encoding="utf-8").splitlines()
    entries = [line.strip() for line in series if line.strip() and not line.lstrip().startswith("#")]
    if not entries or len(set(entries)) != len(entries):
        raise BuildError(f"invalid or empty iDroid GPU patch series: {series_path}")
    patches = {path.name for path in directory.iterdir() if path.name.endswith(".patch")}
    if patches != set(entries) or any(Path(name).name != name or name.startswith(".") for name in entries):
        raise BuildError(f"GPU patch series and patch files disagree: {directory}")
    hasher = hashlib.sha256()
    for name in ("series", *entries):
        contents = (directory / name).read_bytes()
        hasher.update(name.encode("utf-8") + b"\0")
        hasher.update(len(contents).to_bytes(8, "big"))
        hasher.update(contents)
    return hasher.hexdigest()


def reims_headers(source: Path, pin: str, patch_dir: Path, staged: Path) -> tuple[Path, ...]:
    actual = command("git", "-C", source, "rev-parse", "HEAD").decode("ascii").strip()
    if actual != pin:
        raise BuildError(f"Reims source checkout must be at {pin}; got {actual}")
    archive = command("git", "-C", source, "archive", "--format=zip", pin, *REIMS_INCLUDES)
    with zipfile.ZipFile(io.BytesIO(archive)) as contents:
        contents.extractall(staged)
    command("git", "init", "--quiet", staged)
    filters = tuple(f"--include={relative}/**" for relative in REIMS_INCLUDES)
    series = patch_dir / "series"
    entries = [line.strip() for line in series.read_text(encoding="utf-8").splitlines()
               if line.strip() and not line.lstrip().startswith("#")]
    for name in entries:
        patch = patch_dir / name
        normalized_patch = staged / f".{name}.lf.patch"
        normalized_patch.write_bytes(patch.read_bytes().replace(b"\r\n", b"\n"))
        command("git", "-C", staged, "apply", "--check", *filters, normalized_patch)
        command("git", "-C", staged, "apply", *filters, normalized_patch)
    expected = {relative: (source / relative) for relative in REIMS_INCLUDES}
    for relative in REIMS_INCLUDES:
        original = expected[relative]
        if {path.relative_to(original).as_posix() for path in original.rglob("*") if path.is_file()} != {
                path.relative_to(staged / relative).as_posix()
                for path in (staged / relative).rglob("*") if path.is_file()}:
            raise BuildError(f"caller Reims headers do not match the pinned iDroid patch series: {relative}")
        for header in original.rglob("*"):
            if header.is_file() and digest_header(header) != digest_header(
                    staged / relative / header.relative_to(original)):
                raise BuildError(f"caller Reims header is not accounted for by the pinned patch series: {header}")
    paths = tuple(staged / relative for relative in REIMS_INCLUDES)
    for directory, header in zip(paths, ("reims_vgpu.h", "reims_graphics_wire.h", "RgfxContextSlots.hpp")):
        payload._check_path(directory / header, directory=False)
    return paths


def runtime_libraries(runtime: Path, manifest: Path,
                      expected_provenance: dict[str, str]) -> tuple[dict[str, set[str]], dict[str, object]]:
    payload._check_path(runtime, directory=True)
    library_dir = runtime / "lib"
    payload._check_path(library_dir, directory=True)
    libraries = {entry.name: entry for entry in library_dir.iterdir()}
    if len(libraries) >= payload.MAX_FILES or any(
            not payload.SO_NAME.fullmatch(name) or name == payload.LOADER for name in libraries):
        raise BuildError(f"invalid Linux GPU library layout: {library_dir}")
    missing = payload.REQUIRED_LIBRARIES - libraries.keys()
    if missing:
        raise BuildError(f"missing Linux GPU link inputs in {library_dir}: {', '.join(sorted(missing))}")
    libraries[payload.LOADER] = runtime / payload.LOADER
    total = sum(payload._check_path(path, directory=False) for path in libraries.values())
    if total > payload.MAX_PAYLOAD_BYTES:
        raise BuildError("Linux GPU link libraries exceed the payload size budget")
    dependencies = {name: payload._elf_dependencies(path, program=False) for name, path in libraries.items()}
    if "libc.so.6" not in dependencies[REIMS_LIBRARY]:
        raise BuildError(f"{REIMS_LIBRARY} is not linked against GNU libc")
    for name, needed in dependencies.items():
        missing = needed - libraries.keys()
        if missing:
            raise BuildError(f"missing GNU/Linux dependencies of {name}: {', '.join(sorted(missing))}")
    try:
        if payload._check_path(manifest, directory=False) > 1 << 20:
            raise BuildError("runtime build manifest exceeds one MiB")
        recorded = json.loads(manifest.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, json.JSONDecodeError) as error:
        raise BuildError(f"invalid runtime build manifest {manifest}: {error}") from error
    if not isinstance(recorded, dict):
        raise BuildError("runtime build manifest must be a JSON object")
    if any(not isinstance(expected_provenance.get(key), str)
           for key in ("reims-vgpu_commit", "metal2vulkan_commit", "reims-vgpu_patch_series_sha256",
                       "metal2vulkan_patch_series_sha256")):
        raise BuildError("missing internally derived pinned GPU provenance")
    expected = {
        "schema": 1,
        "target": TARGET,
        "idroid_commit": IDROID_PIN,
        "reims_base_commit": expected_provenance["reims-vgpu_commit"],
        "metal2vulkan_base_commit": expected_provenance["metal2vulkan_commit"],
        "reims_patch_series_sha256": expected_provenance["reims-vgpu_patch_series_sha256"],
        "metal2vulkan_patch_series_sha256": expected_provenance["metal2vulkan_patch_series_sha256"],
        "vulkan_headers_commit": VULKAN_HEADERS_PIN,
    }
    if type(recorded.get("schema")) is not int or any(recorded.get(key) != value
                                                       for key, value in expected.items()):
        raise BuildError("runtime manifest does not attest all pinned GPU sources, patch series, and headers")
    recorded_libraries = recorded.get("libraries")
    if not isinstance(recorded_libraries, dict) or set(recorded_libraries) != set(libraries):
        raise BuildError("runtime manifest must hash every runtime library and the GNU loader exactly once")
    for name, path in libraries.items():
        if not isinstance(recorded_libraries.get(name), str) or \
                not re.fullmatch(r"[a-f0-9]{64}", recorded_libraries[name]) or \
                recorded_libraries[name] != digest(path):
            raise BuildError(f"runtime build manifest provenance/hash mismatch: {name}")
    inventory = {"manifest_sha256": digest(manifest),
                 "libraries": [{"name": name, "size_bytes": path.stat().st_size,
                                "sha256": digest(path)} for name, path in sorted(libraries.items())]}
    return dependencies, inventory


def build(source: Path, reims: Path, vulkan_headers: Path, zig: Path, *, runtime: Path | None,
          runtime_manifest: Path | None,
          output: Path) -> dict[str, object]:
    output_parent = output.parent.resolve(strict=True)
    output = output_parent / output.name
    probe_output = output_parent / ("idroid-venus-probe" if runtime is not None else "idroid-venus-probe.o")
    if output.exists() or output.is_symlink() or probe_output.exists() or probe_output.is_symlink():
        raise BuildError(f"refusing to overwrite {output} or {probe_output}")
    if runtime is not None and runtime_manifest is None:
        raise BuildError("linked GPU host and Venus probe require a caller-supplied runtime provenance manifest")
    if runtime is not None:
        payload._check_path(runtime, directory=True)
    version = command(zig, "version").decode("ascii").strip()
    if version != ZIG_VERSION:
        raise BuildError(f"Linux GPU host requires Zig {ZIG_VERSION}; got {version}")

    with tempfile.TemporaryDirectory(prefix=".idroid-gpu-build-", dir=output_parent) as temporary:
        stage = Path(temporary)
        staged_source = stage / "source"
        reims_pin, metal2vulkan_pin, reims_patch_sha, metal2vulkan_patch_sha = stage_host_source(
            source, staged_source)
        provenance = {"reims-vgpu_commit": reims_pin, "metal2vulkan_commit": metal2vulkan_pin,
                      "reims-vgpu_patch_series_sha256": reims_patch_sha,
                      "metal2vulkan_patch_series_sha256": metal2vulkan_patch_sha}
        includes = reims_headers(reims, reims_pin, staged_source / "gpu/patches/reims-vgpu",
                                 stage / "pinned-reims-headers")
        vulkan_headers_pin = command("git", "-C", vulkan_headers, "rev-parse", "HEAD").decode("ascii").strip()
        if vulkan_headers_pin != VULKAN_HEADERS_PIN:
            raise BuildError(f"Vulkan-Headers must be pinned at {VULKAN_HEADERS_PIN}; got {vulkan_headers_pin}")
        if command("git", "-C", vulkan_headers, "status", "--porcelain", "--untracked-files=no", "--",
                   "include/vulkan", "include/vk_video").strip():
            raise BuildError("pinned Vulkan-Headers include tree is modified")
        vulkan_core = vulkan_headers / "include/vulkan/vulkan_core.h"
        vulkan_platform = vulkan_headers / "include/vulkan/vk_platform.h"
        payload._check_path(vulkan_core, directory=False)
        payload._check_path(vulkan_platform, directory=False)
        payload._check_path(PROBE_SOURCE, directory=False)
        libraries = None
        runtime_record = None
        if runtime is not None and runtime_manifest is not None:
            libraries, runtime_record = runtime_libraries(runtime, runtime_manifest, provenance)
        host_object = stage / "gpu-host.o"
        command(zig, "c++", "-target", TARGET, "-std=c++17", "-O2", "-Wall", "-Wextra", "-Werror",
                "-Wno-unused-parameter", *(f"-I{directory}" for directory in includes),
                f"-I{staged_source / 'kernel'}", "-c", staged_source / HOST_SOURCE, "-o", host_object)
        probe_object = stage / "idroid-venus-probe.o"
        command(zig, "cc", "-target", TARGET, "-std=c11", "-O2", "-Wall", "-Wextra", "-Werror",
                f"-I{vulkan_headers / 'include'}", "-c", PROBE_SOURCE, "-o", probe_object)
        host_binary = host_object
        probe_binary = probe_object
        needed: set[str] = set()
        if runtime is not None and libraries is not None:
            host_binary = stage / "gpu-host"
            probe_binary = stage / "idroid-venus-probe"
            command(zig, "c++", "-target", TARGET, host_object, f"-L{runtime / 'lib'}", "-lreims_vgpu",
                    "-pthread", "-ldl", "-Wl,-rpath,$ORIGIN/lib", "-o", host_binary)
            command(zig, "cc", "-target", TARGET, probe_object, "-pthread", "-ldl",
                    "-Wl,-rpath,$ORIGIN/lib", "-o", probe_binary)
            needed = payload._elf_dependencies(host_binary, program=True)
            probe_needed = payload._elf_dependencies(probe_binary, program=True)
            if REIMS_LIBRARY not in needed or REIMS_LIBRARY in probe_needed:
                raise BuildError("GPU host and standalone Venus probe do not have their exact separate link ABIs")
            if "libc.so.6" not in probe_needed:
                raise BuildError("standalone Vulkan probe is not linked against GNU libc")
            for name, deps in (("gpu-host", needed), ("idroid-venus-probe", probe_needed)):
                missing = deps - libraries.keys()
                if missing:
                    raise BuildError(f"missing GNU/Linux dependencies of {name}: {', '.join(sorted(missing))}")
            if REIMS_LIBRARY not in needed:
                raise BuildError(f"linked gpu-host does not depend on {REIMS_LIBRARY}")
        else:
            for binary, name in ((host_binary, "gpu-host"), (probe_binary, "idroid-venus-probe")):
                with binary.open("rb") as compiled:
                    header = compiled.read(20)
                if header[:7] != b"\x7fELF\x02\x01\x01" or header[16:20] != b"\x01\x00\xb7\x00":
                    raise BuildError(f"compiler did not produce a relocatable AArch64 ELF object: {name}")

        for staged, destination in ((host_binary, output), (probe_binary, probe_output)):
            with staged.open("rb") as contents, destination.open("xb") as copied:
                shutil.copyfileobj(contents, copied)
        if runtime is not None:
            output.chmod(0o755)
            probe_output.chmod(0o755)

    report = {"target": TARGET, "zig_version": version, "idroid_commit": IDROID_PIN,
              "reims_base_commit": reims_pin, "metal2vulkan_base_commit": metal2vulkan_pin,
              "reims_patch_series_sha256": reims_patch_sha,
              "metal2vulkan_patch_series_sha256": metal2vulkan_patch_sha,
              "vulkan_headers_commit": vulkan_headers_pin,
              "vulkan_core_sha256": digest(vulkan_core), "vulkan_platform_sha256": digest(vulkan_platform),
              "host_patch_sha256": digest(PATCH), "probe_source_sha256": digest(PROBE_SOURCE),
              "linked": runtime is not None, "executed": False,
              "runtime": runtime_record if runtime is not None else None,
              "artifacts": [{"name": str(output), "kind": "executable" if runtime is not None else "object",
                             "size_bytes": output.stat().st_size,
                             "sha256": digest(output),
                             "needed": sorted(needed) if runtime is not None else []},
                            {"name": str(probe_output),
                             "kind": "executable" if runtime is not None else "object",
                             "size_bytes": probe_output.stat().st_size,
                             "sha256": digest(probe_output),
                             "needed": sorted(probe_needed) if runtime is not None else []}]}
    return report


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--idroid-source", type=Path, required=True, help="checkout at the pinned iDroid revision")
    parser.add_argument("--reims-source", type=Path, required=True, help="iDroid-patched Reims source and headers")
    parser.add_argument("--vulkan-headers", type=Path, required=True,
                        help=f"clean Vulkan-Headers checkout at {VULKAN_HEADERS_PIN}")
    parser.add_argument("--zig", type=Path, help=f"Zig {ZIG_VERSION} executable; defaults to ZIG or PATH")
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--runtime", type=Path, help="link gpu-host and idroid-venus-probe into a GNU/Linux runtime")
    mode.add_argument("--object", type=Path, help="write both unlinked ARM64 Linux ELF objects; PATH names gpu-host.o")
    parser.add_argument("--runtime-manifest", type=Path,
                        help="JSON provenance receipt for a linked runtime's exact source pins and ELF hashes")
    parser.add_argument("--receipt", type=Path, help="write the verified build receipt as JSON at PATH")
    args = parser.parse_args(argv)
    try:
        compiler = args.zig or os.environ.get("ZIG") or shutil.which("zig")
        if not compiler:
            raise BuildError(f"Zig {ZIG_VERSION} was not found; pass --zig")
        runtime = args.runtime.absolute() if args.runtime is not None else None
        output = runtime / "gpu-host" if runtime is not None else args.object
        probe_output = runtime / "idroid-venus-probe" if runtime is not None else output.parent / "idroid-venus-probe.o"
        if args.receipt is not None:
            receipt = args.receipt.absolute()
            if receipt.exists() or receipt.is_symlink() or receipt.parent.resolve(strict=True) != receipt.parent:
                raise BuildError(f"refusing to overwrite a receipt or use a non-canonical receipt parent: {receipt}")
            if receipt in (output.absolute(), probe_output.absolute()):
                raise BuildError("receipt path collides with a GPU executable or object")
        if runtime is not None and args.runtime_manifest is None:
            raise BuildError("--runtime requires --runtime-manifest")
        report = build(args.idroid_source.resolve(strict=True), args.reims_source.resolve(strict=True),
                       args.vulkan_headers.resolve(strict=True), Path(compiler).resolve(strict=True),
                       runtime=runtime,
                       runtime_manifest=args.runtime_manifest.resolve(strict=True) if args.runtime_manifest else None,
                       output=output)
        if args.receipt is not None:
            with args.receipt.open("x", encoding="utf-8", newline="\n") as receipt_file:
                json.dump(report, receipt_file, indent=2, sort_keys=True)
                receipt_file.write("\n")
    except (BuildError, OSError, ValueError, zipfile.BadZipFile) as error:
        print(f"iDroid Linux GPU build failed: {error}", file=sys.stderr)
        return 1
    print(json.dumps(report, indent=2, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
