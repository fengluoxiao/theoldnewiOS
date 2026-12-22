#!/usr/bin/env python3
"""Static, evidence and log-redaction checks for the UniXNU QEMU xcode-27 workflow."""

from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path
import re
import sys


CORE_COMMIT = "62815157e9bd44a910fa8c727ad0f631d834796f"
QEMU_COMMIT = "97b75b1f63c6b7e895cd7646029db741d5fe5488"
UEFI_COMMIT = "f8cd5789f33614fabee0901fbb512b050efbaa58"
FORBIDDEN_ARTIFACT_PATTERNS = (
    ".ipsw",
    ".dmg",
    ".dbr",
    ".macho",
    ".img",
    ".bundle",
    ".key",
    ".pem",
    ".p12",
    "keys/",
    "owner-data/",
    "target-volumes/",
)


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


def _upload_path_blocks(lines: list[str]) -> list[list[str]]:
    blocks: list[list[str]] = []
    index = 0
    while index < len(lines):
        if "uses: actions/upload-artifact@" not in lines[index]:
            index += 1
            continue
        index += 1
        block: list[str] = []
        while index < len(lines) and (not lines[index].strip() or lines[index].startswith(" ")):
            if lines[index].strip().startswith("path:"):
                indent = len(lines[index]) - len(lines[index].lstrip())
                block.append(lines[index])
                index += 1
                while index < len(lines):
                    current = lines[index]
                    if not current.strip():
                        index += 1
                        continue
                    current_indent = len(current) - len(current.lstrip())
                    if current_indent <= indent:
                        break
                    block.append(current)
                    index += 1
                break
            index += 1
        blocks.append(block)
    return blocks


def validate_workflow(path: Path) -> dict[str, object]:
    text = path.read_text(encoding="utf-8")
    lines = text.splitlines()
    errors: list[str] = []
    if "runs-on: xcode-27" not in text:
        errors.append("workflow does not use runs-on: xcode-27")
    if re.search(r"runs-on:\s*(?:ubuntu|linux|windows)", text, re.IGNORECASE):
        errors.append("workflow contains a non-xcode-27 runner")
    if "computer-use" in text.lower() or re.search(r"\bwsl\b", text, re.IGNORECASE):
        errors.append("workflow references a prohibited desktop/WSL path")
    for commit in (CORE_COMMIT, QEMU_COMMIT, UEFI_COMMIT):
        if commit not in text:
            errors.append(f"workflow does not pin upstream commit {commit}")
    if "UNIXNU_QEMU_ACCEL: tcg" not in text and "UNIXNU_QEMU_ACCEL=tcg" not in text:
        errors.append("workflow does not explicitly select the TCG accelerator")
    if "--os-root" not in text or "--accel tcg" not in text:
        errors.append("workflow does not launch the upstream OS-root TCG boot")
    if "unixnu_qemu_observe.py" not in text:
        errors.append("workflow does not run the SpringBoard/frame observer")
    if "unixnu_qemu_prepare.py" not in text:
        errors.append("workflow does not stage range-fetched volumes and trust inputs")
    blocks = _upload_path_blocks(lines)
    if not blocks or not any(block for block in blocks):
        errors.append("workflow has no reviewable artifact path block")
    for block in blocks:
        joined = "\n".join(block).lower()
        for forbidden in FORBIDDEN_ARTIFACT_PATTERNS:
            if forbidden in joined:
                errors.append(f"artifact upload path includes forbidden firmware/input pattern {forbidden}")
        if block and "evidence" not in joined:
            errors.append("artifact upload block does not target the small evidence directory")
    if errors:
        raise ValueError("; ".join(errors))
    return {
        "schema": 1,
        "workflow": str(path),
        "runs_on": "xcode-27",
        "core_commit": CORE_COMMIT,
        "qemu_commit": QEMU_COMMIT,
        "uefi_commit": UEFI_COMMIT,
        "artifact_upload_blocks": len(blocks),
        "status": "passed",
    }


def verify_evidence(path: Path) -> dict[str, object]:
    evidence = json.loads(path.read_text(encoding="utf-8"))
    errors: list[str] = []
    if evidence.get("schema") != 1:
        errors.append("schema is not 1")
    if "not embedded iOS27 app proof" not in str(evidence.get("scope", "")):
        errors.append("scope does not distinguish standalone CI from embedded iOS27 proof")
    if evidence.get("passed") is not True:
        errors.append("passed is not true")
    if evidence.get("springboard_running") is not True:
        errors.append("SpringBoard was not running")
    if not isinstance(evidence.get("springboard_pid"), int) or evidence["springboard_pid"] <= 0:
        errors.append("SpringBoard PID is missing")
    if int(evidence.get("max_native_legacy_stage", 0)) < 10:
        errors.append("original legacy display did not reach stage 10")
    if int(evidence.get("max_native_legacy_frame_count", 0)) <= 0:
        errors.append("original legacy display did not retire a frame")
    processes = evidence.get("last_processes")
    if not isinstance(processes, list) or not any(
        row.get("name") == "SpringBoard" and row.get("state") == "run"
        for row in processes
        if isinstance(row, dict)
    ):
        errors.append("process snapshot has no running SpringBoard")
    screenshot = evidence.get("screenshot")
    if not isinstance(screenshot, dict):
        errors.append("proof screenshot metadata is missing")
    else:
        shot_path = path.parent / str(screenshot.get("file", ""))
        if not shot_path.is_file():
            errors.append("proof screenshot file is missing")
        else:
            if shot_path.resolve().parent != path.parent.resolve():
                errors.append("proof screenshot is outside the evidence directory")
            if sha256_file(shot_path) != screenshot.get("sha256"):
                errors.append("proof screenshot sha256 mismatch")
            if int(screenshot.get("width", 0)) <= 0 or int(screenshot.get("height", 0)) <= 0:
                errors.append("proof screenshot dimensions are invalid")
            if int(screenshot.get("distinct_sampled_colors", 0)) < 4:
                errors.append("proof screenshot has too few colors")
            if float(screenshot.get("nonblack_fraction", 0.0)) < 0.002:
                errors.append("proof screenshot is nearly all black")
            if float(screenshot.get("bright_fraction", 0.0)) < 0.0005:
                errors.append("proof screenshot has no meaningful bright content")
    kernel_log = evidence.get("kernel_log")
    if not isinstance(kernel_log, dict) or not kernel_log.get("file"):
        errors.append("kernel log metadata is missing")
    elif kernel_log.get("sha256"):
        log_path = path.parent / str(kernel_log["file"])
        if not log_path.is_file() or sha256_file(log_path) != kernel_log["sha256"]:
            errors.append("kernel log file is missing or its sha256 differs")
    if not isinstance(evidence.get("samples"), list) or not evidence["samples"]:
        errors.append("observer recorded no samples")
    if errors:
        raise ValueError("; ".join(errors))
    return {
        "schema": 1,
        "evidence": str(path),
        "status": "passed",
        "springboard_pid": evidence["springboard_pid"],
        "max_native_legacy_stage": evidence["max_native_legacy_stage"],
        "max_native_legacy_frame_count": evidence["max_native_legacy_frame_count"],
        "screenshot_sha256": screenshot["sha256"],
        "samples": len(evidence["samples"]),
    }


def collect_logs(
    inputs: list[Path],
    output: Path,
    *,
    masks: tuple[str, ...],
    max_bytes: int = 20 << 20,
) -> dict[str, object]:
    output.mkdir(parents=True, exist_ok=True)
    copied: list[dict[str, object]] = []
    for source in inputs:
        if source.is_file():
            candidates = [source]
        elif source.is_dir():
            candidates = sorted(source.rglob("*.log"))
        else:
            continue
        for path in candidates:
            try:
                if path.is_symlink() or not path.is_file() or path.stat().st_size > max_bytes:
                    continue
                raw = path.read_bytes()
            except OSError:
                continue
            if b"\0" in raw[:4096]:
                continue
            try:
                text = raw.decode("utf-8")
            except UnicodeDecodeError:
                text = raw.decode("utf-8", "replace")
            sanitized = sanitize_text(text, masks)
            if source.is_file():
                relative = Path(source.name)
            else:
                relative = path.relative_to(source)
            destination = output / relative
            destination.parent.mkdir(parents=True, exist_ok=True)
            destination.write_text(sanitized, encoding="utf-8")
            copied.append(
                {
                    "path": relative.as_posix(),
                    "source": str(path),
                    "original_bytes": len(raw),
                    "sanitized_bytes": destination.stat().st_size,
                    "sha256": sha256_file(destination),
                }
            )
    index = {
        "schema": 1,
        "scope": "text build logs only; no firmware, disk images, trust modules, kernels or keys",
        "logs": copied,
    }
    (output / "build-log-index.json").write_text(
        json.dumps(index, indent=2, sort_keys=True) + "\n", encoding="utf-8"
    )
    return index


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--workflow", type=Path, help="validate the workflow's static safety properties")
    mode.add_argument("--evidence", type=Path, help="verify boot-evidence.json and its bound screenshot/log")
    mode.add_argument("--collect-logs", action="store_true", help="sanitize selected text logs")
    parser.add_argument("--input", action="append", default=[], type=Path)
    parser.add_argument("--output", type=Path)
    parser.add_argument("--mask", action="append", default=[])
    args = parser.parse_args()
    masks = tuple(args.mask)
    if args.workflow:
        result = validate_workflow(args.workflow)
    elif args.evidence:
        result = verify_evidence(args.evidence)
    else:
        if not args.output:
            parser.error("--collect-logs requires --output")
        result = collect_logs(args.input, args.output, masks=masks)
    print(json.dumps(result, indent=2, sort_keys=True))
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except ValueError as error:
        print(f"unixnu_qemu_contract: {error}", file=sys.stderr)
        raise SystemExit(2)
