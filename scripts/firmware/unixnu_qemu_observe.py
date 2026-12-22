#!/usr/bin/env python3
"""Observe a running upstream UniXNU-qemu TCG boot and preserve reviewable proof.

The upstream runner takes screenshots through QMP, while ``qemu-ps.py`` reads the
guest's real ``allproc`` list and display counters through guest physical memory.
This observer runs beside ``run-qemu.py`` and combines both sources.  It declares
success only when SpringBoard is running for at least one sampling interval, the
original legacy display has retired at least one frame, and a post-SpringBoard
screenshot is a non-blank RGB image.

Only small text evidence and the proof screenshot are written.  Disk images,
firmware, kernels, trust caches and keys are never copied into the output tree.
"""

from __future__ import annotations

import argparse
import datetime
import hashlib
import json
from pathlib import Path
import re
import shutil
import socket
import struct
import subprocess
import sys
import time
import zlib


PROCESS_LINE = re.compile(r"^\s*(\d+)\s+(idle|run|stop|zombie|reaped)\s+(.+?)\s*$")
COUNTER_LINE = re.compile(r"^([A-Za-z_][A-Za-z0-9_]*)\s*=\s*(\d+)")
SCREENSHOT_NAME = re.compile(r"^screen-(\d+)s\.png$")


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        while chunk := stream.read(4 << 20):
            digest.update(chunk)
    return digest.hexdigest()


def sanitize_text(text: str, masks: tuple[str, ...] = ()) -> str:
    for value in masks:
        if value:
            text = text.replace(value, "***")
    text = re.sub(
        r"https?://[^\s\"']*[?&](?:token|sig|signature|key|X-Amz-Signature)=[^\s\"']*",
        "***",
        text,
        flags=re.IGNORECASE,
    )
    text = re.sub(r"(?i)(authorization:\s*(?:bearer|basic)\s+)\S+", r"\1***", text)
    return text


def parse_processes(text: str) -> list[dict[str, object]]:
    rows: list[dict[str, object]] = []
    for line in text.splitlines():
        match = PROCESS_LINE.match(line)
        if match:
            rows.append(
                {
                    "pid": int(match.group(1)),
                    "state": match.group(2),
                    "name": match.group(3).strip(),
                }
            )
    return rows


def parse_counters(text: str) -> dict[str, int]:
    result: dict[str, int] = {}
    for line in text.splitlines():
        match = COUNTER_LINE.match(line.strip())
        if match:
            result[match.group(1)] = int(match.group(2))
    return result


def png_pixel_stats(path: Path) -> dict[str, object]:
    """Inspect the RGB PNG written by run-qemu.py without external packages."""
    raw = path.read_bytes()
    if raw[:8] != b"\x89PNG\r\n\x1a\n":
        raise ValueError(f"{path.name} is not a PNG")
    at = 8
    width = height = None
    idat = bytearray()
    while at + 12 <= len(raw):
        length = struct.unpack_from(">I", raw, at)[0]
        kind = raw[at + 4:at + 8]
        body = raw[at + 8:at + 8 + length]
        at += 12 + length
        if kind == b"IHDR":
            width, height, depth, color, compression, filtering, interlace = struct.unpack(
                ">IIBBBBB", body
            )
            if (depth, color, compression, filtering, interlace) != (8, 2, 0, 0, 0):
                raise ValueError(
                    "only the non-interlaced 8-bit RGB PNG written by run-qemu.py is supported"
                )
        elif kind == b"IDAT":
            idat.extend(body)
        elif kind == b"IEND":
            break
    if not width or not height:
        raise ValueError(f"{path.name} has no valid IHDR")
    scanlines = zlib.decompress(bytes(idat))
    stride = width * 3
    if len(scanlines) != height * (stride + 1):
        raise ValueError(f"{path.name} has an unexpected decompressed size")
    # Sample a deterministic grid across the image.  This is sufficient to reject a
    # blank/solid screen while keeping pure-Python inspection fast on a runner.
    x_step = max(1, width // 128)
    y_step = max(1, height // 96)
    colors: set[tuple[int, int, int]] = set()
    samples = total_luma = bright = nonblack = 0
    for y in range(y_step // 2, height, y_step):
        row = y * (stride + 1)
        if scanlines[row] != 0:
            raise ValueError("run-qemu.py PNG unexpectedly uses a scanline filter")
        row += 1
        for x in range(x_step // 2, width, x_step):
            offset = row + x * 3
            red, green, blue = scanlines[offset:offset + 3]
            luma = (54 * red + 183 * green + 19 * blue) // 256
            colors.add((red, green, blue))
            samples += 1
            total_luma += luma
            bright += luma >= 120
            nonblack += luma >= 8
    if not samples:
        raise ValueError(f"{path.name} has no sampled pixels")
    return {
        "width": width,
        "height": height,
        "sample_count": samples,
        "distinct_sampled_colors": len(colors),
        "mean_luma": round(total_luma / samples, 3),
        "bright_fraction": round(bright / samples, 5),
        "nonblack_fraction": round(nonblack / samples, 5),
    }


def _run_text(command: list[str], timeout: float = 90.0) -> tuple[int, str, str]:
    try:
        result = subprocess.run(
            command,
            capture_output=True,
            text=True,
            errors="replace",
            timeout=timeout,
        )
        return result.returncode, result.stdout, result.stderr
    except subprocess.TimeoutExpired as error:
        stdout = error.stdout or ""
        stderr = error.stderr or ""
        if isinstance(stdout, bytes):
            stdout = stdout.decode("utf-8", "replace")
        if isinstance(stderr, bytes):
            stderr = stderr.decode("utf-8", "replace")
        return 124, stdout, stderr + f"\nobserver command timed out after {timeout}s"


def _qmp_socket(run_dir: Path) -> Path:
    text = (run_dir / "command.txt").read_text(encoding="utf-8", errors="replace")
    match = re.search(r"-qmp unix:([^,]+),", text)
    if not match:
        raise ValueError("run command has no QMP Unix socket")
    return Path(match.group(1))


def _send_qmp_quit(run_dir: Path, timeout: float = 12.0) -> bool:
    try:
        sock_path = _qmp_socket(run_dir)
    except (OSError, ValueError):
        return False
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        try:
            with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as connection:
                connection.settimeout(2.0)
                connection.connect(str(sock_path))
                stream = connection.makefile("rwb", buffering=0)
                stream.readline()
                stream.write(b'{"execute":"qmp_capabilities"}\n')
                while True:
                    reply = json.loads(stream.readline())
                    if "return" in reply or "error" in reply:
                        break
                stream.write(b'{"execute":"quit"}\n')
                return True
        except (OSError, ValueError, json.JSONDecodeError):
            time.sleep(0.25)
    return False


def _write_json(path: Path, value: object) -> None:
    temporary = path.with_suffix(path.suffix + ".partial")
    temporary.write_text(json.dumps(value, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    temporary.replace(path)


def _newest_screenshot(run_dir: Path) -> Path | None:
    candidates: list[tuple[float, Path]] = []
    for path in run_dir.glob("screen-*.png"):
        if SCREENSHOT_NAME.match(path.name):
            try:
                candidates.append((path.stat().st_mtime, path))
            except OSError:
                pass
    return max(candidates, default=(0.0, None), key=lambda item: item[0])[1]


def _discover_run_dir(run_root: Path, existing: set[str]) -> Path | None:
    if not run_root.is_dir():
        return None
    candidates = sorted(
        (
            path
            for path in run_root.iterdir()
            if path.is_dir() and path.name not in existing and (path / "command.txt").is_file()
        ),
        key=lambda path: path.stat().st_mtime_ns,
    )
    return candidates[-1] if candidates else None


def _sample_qemu(
    qemu_ps: Path,
    run_dir: Path,
    output_dir: Path,
    masks: tuple[str, ...],
) -> dict[str, object]:
    sample: dict[str, object] = {
        "timestamp": datetime.datetime.now(datetime.timezone.utc).isoformat(),
        "processes": [],
        "counters": {},
        "errors": [],
    }
    status, stdout, stderr = _run_text(
        [sys.executable, str(qemu_ps), "--run", str(run_dir)], timeout=90.0
    )
    if status == 0:
        sample["processes"] = parse_processes(stdout)
        (output_dir / "processes.txt").write_text(
            sanitize_text(stdout, masks), encoding="utf-8"
        )
    else:
        sample["errors"].append(f"qemu-ps processes exit {status}: {sanitize_text(stderr, masks)[-500:]}")

    status, stdout, stderr = _run_text(
        [
            sys.executable,
            str(qemu_ps),
            "--run",
            str(run_dir),
            "--value",
            "native_legacy_stage",
            "--value",
            "native_legacy_frame_count",
            "--value",
            "native_legacy_client_calls",
        ],
        timeout=90.0,
    )
    if status == 0:
        sample["counters"] = parse_counters(stdout)
    else:
        sample["errors"].append(f"qemu-ps counters exit {status}: {sanitize_text(stderr, masks)[-500:]}")

    kernel_log = output_dir / "kernel.log.partial"
    status, stdout, stderr = _run_text(
        [
            sys.executable,
            str(qemu_ps),
            "--run",
            str(run_dir),
            "--log",
            str(kernel_log),
        ],
        timeout=90.0,
    )
    if status == 0 and kernel_log.is_file():
        sanitized = sanitize_text(
            kernel_log.read_text(encoding="utf-8", errors="replace"), masks
        )
        kernel_log.write_text(sanitized, encoding="utf-8")
        kernel_log.replace(output_dir / "kernel.log")
    else:
        kernel_log.unlink(missing_ok=True)
        sample["errors"].append(f"qemu-ps log exit {status}: {sanitize_text(stderr, masks)[-500:]}")
    return sample


def observe(
    run_root: Path,
    qemu_ps: Path,
    output_dir: Path,
    *,
    timeout_seconds: float,
    sample_seconds: float,
    screenshot_settle_seconds: float,
    masks: tuple[str, ...],
    existing: set[str],
    launcher_exit_file: Path | None = None,
) -> tuple[bool, dict[str, object]]:
    output_dir.mkdir(parents=True, exist_ok=True)
    started_monotonic = time.monotonic()
    started_wall = datetime.datetime.now(datetime.timezone.utc).isoformat()
    deadline = started_monotonic + timeout_seconds
    run_dir: Path | None = None
    springboard_seen_monotonic: float | None = None
    springboard_seen_epoch: float | None = None
    max_frame_count = 0
    max_stage = 0
    latest_screenshot: Path | None = None
    latest_stats: dict[str, object] | None = None
    samples: list[dict[str, object]] = []
    last_processes: list[dict[str, object]] = []
    current_springboard: list[dict[str, object]] = []

    while time.monotonic() < deadline:
        launcher_exited = bool(launcher_exit_file and launcher_exit_file.is_file())
        if launcher_exited:
            break
        if run_dir is None:
            run_dir = _discover_run_dir(run_root, existing)
            if run_dir is None:
                time.sleep(min(2.0, sample_seconds))
                continue
        try:
            sample = _sample_qemu(qemu_ps, run_dir, output_dir, masks)
        except OSError as error:
            sample = {
                "timestamp": datetime.datetime.now(datetime.timezone.utc).isoformat(),
                "processes": [],
                "counters": {},
                "errors": [f"observer I/O error: {error}"],
            }
        sample["elapsed_seconds"] = round(time.monotonic() - started_monotonic, 3)
        samples.append(sample)
        processes = sample.get("processes", [])
        if isinstance(processes, list) and processes:
            last_processes = processes
            current_springboard = [
                row
                for row in processes
                if row.get("name") == "SpringBoard" and row.get("state") == "run"
            ]
        else:
            current_springboard = []
        counters = sample.get("counters", {})
        if isinstance(counters, dict):
            max_frame_count = max(max_frame_count, int(counters.get("native_legacy_frame_count", 0)))
            max_stage = max(max_stage, int(counters.get("native_legacy_stage", 0)))
        if current_springboard and springboard_seen_monotonic is None:
            springboard_seen_monotonic = time.monotonic()
            springboard_seen_epoch = time.time()

        screenshot = _newest_screenshot(run_dir)
        if screenshot is not None:
            try:
                stats = png_pixel_stats(screenshot)
                latest_screenshot = screenshot
                latest_stats = stats
            except (OSError, ValueError, zlib.error, struct.error) as error:
                sample["errors"].append(f"screenshot invalid: {error}")

        if (
            current_springboard
            and springboard_seen_monotonic is not None
            and time.monotonic() - springboard_seen_monotonic >= screenshot_settle_seconds
            and latest_screenshot is not None
            and latest_stats is not None
            and springboard_seen_epoch is not None
            and latest_screenshot.stat().st_mtime >= springboard_seen_epoch
        ):
            proof_screenshot = output_dir / "proof-screen.png"
            shutil.copy2(latest_screenshot, proof_screenshot)
            serial = run_dir / "serial.log"
            if serial.is_file():
                (output_dir / "serial.log").write_text(
                    sanitize_text(
                        serial.read_text(encoding="utf-8", errors="replace"), masks
                    ),
                    encoding="utf-8",
                )
            passed = (
                max_frame_count > 0
                and max_stage >= 10
                and int(latest_stats["distinct_sampled_colors"]) >= 4
                and int(latest_stats["sample_count"]) > 0
                and float(latest_stats["nonblack_fraction"]) >= 0.002
                and float(latest_stats["bright_fraction"]) >= 0.0005
            )
            evidence = {
                "schema": 1,
                "scope": "xcode-27 standalone UniXNU-qemu TCG boot; not embedded iOS27 app proof",
                "started_at": started_wall,
                "finished_at": datetime.datetime.now(datetime.timezone.utc).isoformat(),
                "passed": passed,
                "run_directory": str(run_dir),
                "springboard_running": bool(current_springboard),
                "springboard_pid": current_springboard[0]["pid"] if current_springboard else None,
                "max_native_legacy_stage": max_stage,
                "max_native_legacy_frame_count": max_frame_count,
                "screenshot": {
                    "file": proof_screenshot.name,
                    "sha256": sha256_file(proof_screenshot),
                    **latest_stats,
                },
                "kernel_log": {
                    "file": "kernel.log",
                    "sha256": sha256_file(output_dir / "kernel.log")
                    if (output_dir / "kernel.log").is_file()
                    else None,
                },
                "last_processes": last_processes,
                "samples": samples,
            }
            _write_json(output_dir / "boot-evidence.json", evidence)
            _send_qmp_quit(run_dir)
            return passed, evidence
        time.sleep(max(0.25, sample_seconds))

    if run_dir is not None:
        serial = run_dir / "serial.log"
        if serial.is_file():
            (output_dir / "serial.log").write_text(
                sanitize_text(serial.read_text(encoding="utf-8", errors="replace"), masks),
                encoding="utf-8",
            )
        if latest_screenshot is not None:
            shutil.copy2(latest_screenshot, output_dir / "last-screen.png")
        _send_qmp_quit(run_dir)
    evidence = {
        "schema": 1,
        "scope": "xcode-27 standalone UniXNU-qemu TCG boot; not embedded iOS27 app proof",
        "started_at": started_wall,
        "finished_at": datetime.datetime.now(datetime.timezone.utc).isoformat(),
        "passed": False,
        "failure": "SpringBoard/frame/screenshot proof was not established before timeout",
        "run_directory": str(run_dir) if run_dir else None,
        "springboard_running": False,
        "max_native_legacy_stage": max_stage,
        "max_native_legacy_frame_count": max_frame_count,
        "screenshot": (
            {
                "file": "last-screen.png",
                "sha256": sha256_file(output_dir / "last-screen.png"),
                **latest_stats,
            }
            if latest_screenshot is not None and latest_stats is not None
            else None
        ),
        "kernel_log": {
            "file": "kernel.log",
            "sha256": sha256_file(output_dir / "kernel.log")
            if (output_dir / "kernel.log").is_file()
            else None,
        },
        "last_processes": last_processes,
        "samples": samples,
    }
    _write_json(output_dir / "boot-evidence.json", evidence)
    return False, evidence


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--run-root", type=Path, required=True, help="UniXNU out/qemu/run root")
    parser.add_argument("--qemu-ps", type=Path, required=True, help="upstream qemu-ps.py")
    parser.add_argument("--output-dir", type=Path, required=True, help="small evidence output directory")
    parser.add_argument("--timeout-seconds", type=float, default=1200.0)
    parser.add_argument("--sample-seconds", type=float, default=20.0)
    parser.add_argument("--screenshot-settle-seconds", type=float, default=25.0)
    parser.add_argument("--mask", action="append", default=[], help="literal value to redact from logs")
    parser.add_argument(
        "--launcher-exit-file",
        type=Path,
        help="marker written by the shell wrapper when run-qemu.py exits",
    )
    args = parser.parse_args()

    existing = (
        {path.name for path in args.run_root.iterdir() if path.is_dir()}
        if args.run_root.is_dir()
        else set()
    )
    passed, evidence = observe(
        args.run_root,
        args.qemu_ps,
        args.output_dir,
        timeout_seconds=args.timeout_seconds,
        sample_seconds=args.sample_seconds,
        screenshot_settle_seconds=args.screenshot_settle_seconds,
        masks=tuple(args.mask),
        existing=existing,
        launcher_exit_file=args.launcher_exit_file,
    )
    print(
        json.dumps(
            {
                "passed": passed,
                "springboard_running": evidence.get("springboard_running"),
                "max_stage": evidence.get("max_native_legacy_stage"),
                "max_frame_count": evidence.get("max_native_legacy_frame_count"),
                "screenshot": evidence.get("screenshot"),
            },
            indent=2,
            sort_keys=True,
        )
    )
    return 0 if passed else 2


if __name__ == "__main__":
    raise SystemExit(main())
