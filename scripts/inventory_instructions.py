#!/usr/bin/env python3
"""Inventory ARM32 code in any unencrypted IPA/Mach-O against the real interpreter.

Requires Capstone 5 (analysis only, never linked into the iOS app). Function
starts and symbol Thumb flags determine instruction boundaries. LC_DATA_IN_CODE
is excluded. This finds missing decoders ahead of gameplay; it is not a CPU
semantic conformance test, CFG reachability proof, or application compatibility
certificate. Indirect/generated code and unlabelled embedded data remain limits.
"""
from pathlib import Path
import argparse
from bisect import bisect_right
from collections import Counter
import json
import struct
import subprocess
import zipfile

from capstone import Cs, CS_ARCH_ARM, CS_MODE_ARM, CS_MODE_THUMB

MAGIC_ARM32 = b"\xce\xfa\xed\xfe"
MAGIC_FAT = b"\xca\xfe\xba\xbe"


def arm_slices(raw):
    if raw[:4] == MAGIC_ARM32:
        if struct.unpack_from("<I", raw, 4)[0] == 12:
            yield "arm32", raw
    elif raw[:4] == MAGIC_FAT:
        for index in range(struct.unpack_from(">I", raw, 4)[0]):
            cpu, subtype, offset, size, _ = struct.unpack_from(">IIIII", raw, 8 + 20 * index)
            if cpu == 12:
                yield f"arm32-subtype-{subtype}", raw[offset:offset + size]


def images(path):
    if zipfile.is_zipfile(path):
        with zipfile.ZipFile(path) as archive:
            for entry in archive.infolist():
                if entry.is_dir() or entry.file_size < 28:
                    continue
                with archive.open(entry) as stream:
                    magic = stream.read(4)
                    if magic not in (MAGIC_ARM32, MAGIC_FAT):
                        continue
                    raw = magic + stream.read()
                for architecture, data in arm_slices(raw):
                    yield f"{path.name}:{entry.filename}:{architecture}", data
    else:
        if path.suffix.lower() == ".ipa":
            raise ValueError(f"{path}: unreadable ZIP directory; analyse its recovered, unchanged executable explicitly")
        for architecture, data in arm_slices(path.read_bytes()):
            yield f"{path.name}:{architecture}", data


def uleb_values(data):
    value = shift = 0
    for byte in data:
        value |= (byte & 127) << shift
        if byte & 128:
            shift += 7
            if shift > 63:
                raise ValueError("Invalid function-start ULEB")
        else:
            if not value:
                return
            yield value
            value = shift = 0
    if shift:
        raise ValueError("Truncated function-start ULEB")


def layout(data):
    sections, commands, text_base = [], [], None
    offset = 28
    for _ in range(struct.unpack_from("<I", data, 16)[0]):
        cmd, size = struct.unpack_from("<II", data, offset)
        if size < 8 or offset + size > len(data):
            raise ValueError("Invalid Mach-O load command")
        commands.append((cmd, offset))
        if cmd == 1:  # LC_SEGMENT
            segment, address = struct.unpack_from("<16sI", data, offset + 8)
            if segment.rstrip(b"\0") == b"__TEXT":
                text_base = address
            for index in range(struct.unpack_from("<I", data, offset + 48)[0]):
                fields = struct.unpack_from("<16s16sIIIIIIIII", data, offset + 56 + index * 68)
                name, _, address, length, file_offset, _, _, _, flags, _, _ = fields
                sections.append(dict(name=name.rstrip(b"\0").decode(), address=address,
                                     size=length, offset=file_offset,
                                     code=bool(flags & 0x80000400)))
        if cmd == 0x21 and struct.unpack_from("<I", data, offset + 16)[0]:
            raise ValueError("Encrypted ARM32 code cannot be inventoried")
        offset += size
    starts, excluded = {}, []
    for cmd, offset in commands:
        if cmd == 0x26 and text_base is not None:  # LC_FUNCTION_STARTS
            file_offset, length = struct.unpack_from("<II", data, offset + 8)
            address = text_base
            for delta in uleb_values(data[file_offset:file_offset + length]):
                address += delta
                starts[address & ~1] = bool(address & 1)
        if cmd == 0x29:  # LC_DATA_IN_CODE offsets are relative to Mach-O header.
            file_offset, length = struct.unpack_from("<II", data, offset + 8)
            for item in range(file_offset, file_offset + length, 8):
                address, count, _kind = struct.unpack_from("<IHH", data, item)
                excluded.append((address, address + count))
        if cmd == 2:  # N_SECT, excluding debug symbols; N_ARM_THUMB_DEF.
            symoff, count, _, _ = struct.unpack_from("<IIII", data, offset + 8)
            for index in range(count):
                _, typ, section, desc, address = struct.unpack_from("<IBBHI", data, symoff + 12 * index)
                if typ & 0xe0 or typ & 0xe != 0xe or not 0 < section <= len(sections):
                    continue
                if sections[section - 1]["code"]:
                    starts[address & ~1] = bool(desc & 8 or address & 1)
    return sections, starts, sorted(excluded)


def inventory_image(name, data, unique):
    sections, starts, excluded = layout(data)
    excluded_offsets = [lo for lo, _ in excluded]
    counts = Counter()
    arm, thumb = Cs(CS_ARCH_ARM, CS_MODE_ARM), Cs(CS_ARCH_ARM, CS_MODE_THUMB)
    for section in sections:
        if not section["code"]:
            continue
        begin, end = section["address"], section["address"] + section["size"]
        functions = sorted((address, mode) for address, mode in starts.items() if begin <= address < end)
        if not functions:
            counts["unlabelled_code_bytes"] += section["size"]
            continue
        counts["unlabelled_code_bytes"] += functions[0][0] - begin
        for index, (address, is_thumb) in enumerate(functions):
            stop = functions[index + 1][0] if index + 1 < len(functions) else end
            first = section["offset"] + address - begin
            last = section["offset"] + stop - begin
            spans = [(first, last)]
            # Remove compiler-marked literal pools and jump tables before decode.
            initial = max(0, bisect_right(excluded_offsets, first) - 1)
            for lo, hi in excluded[initial:]:
                if lo >= last:
                    break
                if hi <= first:
                    continue
                clipped = []
                for a, b in spans:
                    if lo >= b or hi <= a:
                        clipped.append((a, b))
                    else:
                        counts["excluded_data_bytes"] += min(b, hi) - max(a, lo)
                        if a < lo:
                            clipped.append((a, lo))
                        if hi < b:
                            clipped.append((hi, b))
                spans = clipped
            for a, b in spans:
                # A byte-sized jump table can leave a padding byte before the
                # next instruction. Never resume Thumb decoding at an odd PC.
                alignment = 2 if is_thumb else 4
                aligned = a + (-(begin + a - section["offset"]) % alignment)
                counts["padding_bytes"] += min(b, aligned) - a
                a = min(b, aligned)
                cursor = a
                decoder = thumb if is_thumb else arm
                # disasm_lite avoids millions of temporary Python instruction objects.
                for pc, size, mnemonic, operands in decoder.disasm_lite(
                        data[a:b], begin + a - section["offset"]):
                    key = ("thumb" if is_thumb else "arm", data[cursor:cursor + size].hex())
                    item = unique.setdefault(key, dict(mnemonic=mnemonic, operands=operands,
                                                       count=0, examples=[]))
                    item["count"] += 1
                    if len(item["examples"]) < 3:
                        item["examples"].append(dict(image=name, address=f"0x{pc:x}"))
                    counts["decoded_instructions"] += 1
                    counts["decoded_bytes"] += size
                    cursor += size
                counts["undecoded_bytes"] += b - cursor
    return dict(image=name, **counts)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("inputs", nargs="+", type=Path)
    parser.add_argument("--classifier", required=True, type=Path,
                        help="cargo build --release --manifest-path tests/cpu-harness/Cargo.toml --bin classify")
    parser.add_argument("--output", required=True, type=Path)
    args = parser.parse_args()
    unique, summaries = {}, []
    for path in args.inputs:
        image_count = 0
        for name, data in images(path):
            image_count += 1
            summary = inventory_image(name, data, unique)
            summaries.append(summary)
            print(json.dumps(summary), flush=True)
        if not image_count:
            raise ValueError(f"{path}: no ARM32 Mach-O image found; file was not scanned")
    keys = list(unique)
    payload = "".join(f"{mode} {encoding}\n" for mode, encoding in keys)
    args.output.parent.mkdir(parents=True, exist_ok=True)
    with args.output.with_suffix(".stderr.log").open("w", encoding="utf-8") as log:
        run = subprocess.run([str(args.classifier.resolve())], input=payload,
                             text=True, stdout=subprocess.PIPE, stderr=log, check=True, timeout=600)
    statuses = run.stdout.splitlines()
    if len(statuses) != len(keys):
        raise ValueError("Classifier did not return one result per instruction")
    groups = {}
    for (mode, encoding), status in zip(keys, statuses):
        item = unique[(mode, encoding)]
        key = (status, item["mnemonic"])
        group = groups.setdefault(key, dict(status=status, mnemonic=item["mnemonic"],
                                            occurrences=0, unique_encodings=0, samples=[]))
        group["occurrences"] += item["count"]
        group["unique_encodings"] += 1
        if len(group["samples"]) < 5:
            group["samples"].append(dict(mode=mode, bytes=encoding, **item))
    result = dict(images=summaries, unique_encodings=len(unique),
                  limitations=["Accepted means this isolated encoding executed, not validated semantics.",
                               "Memory-limited execution cannot establish decoder correctness.",
                               "Only metadata-labelled functions scanned; indirect/generated code may be missed.",
                               "Unlabelled data in code can produce false candidates; check samples before implementing."],
                  groups=sorted(groups.values(), key=lambda group: (group["status"], -group["occurrences"])))
    args.output.write_text(json.dumps(result, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(dict(unique_encodings=len(unique), statuses=dict(Counter(statuses)),
                         report=str(args.output))), flush=True)


if __name__ == "__main__":
    main()
