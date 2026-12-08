#!/usr/bin/env python3
"""Generate offline ARM expectations for structure, lane and replicate transfers.

Analysis dependencies only: unicorn==2.1.4 capstone==5.0.9.
"""
from pathlib import Path
from capstone import Cs, CS_ARCH_ARM, CS_MODE_ARM
from unicorn import Uc, UcError, UC_ARCH_ARM, UC_MODE_ARM
from unicorn.arm_const import UC_ARM_REG_FPEXC, UC_ARM_REG_D0, UC_ARM_REG_R2, UC_ARM_REG_R3

decoder = Cs(CS_ARCH_ARM, CS_MODE_ARM)
instructions = set()
for load in range(2):
    for d in [0, 24]:
        d_bits = (d & 15) << 12 | (d >> 4) << 22
        for wb in [15, 13, 3]:
            for kind in range(11):
                for size in range(4):
                    instruction = 0xf4020000 | load << 21 | d_bits | kind << 8 | size << 6 | wb
                    decoded = list(decoder.disasm(instruction.to_bytes(4, "little"), 0x1000))
                    if len(decoded) == 1 and decoded[0].mnemonic.startswith(("vld", "vst")):
                        instructions.add(instruction)
            for structures in range(1, 5):
                for size in range(3):
                    for lane in range(8 >> size):
                        for increment in range(2 if size else 1):
                            index_align = lane << (5 + size) | (increment << (4 + size) if size else 0)
                            instruction = 0xf4820000 | load << 21 | d_bits | size << 10 | (structures - 1) << 8 | index_align | wb
                            decoded = list(decoder.disasm(instruction.to_bytes(4, "little"), 0x1000))
                            if len(decoded) == 1 and decoded[0].mnemonic.startswith(("vld", "vst")):
                                instructions.add(instruction)
                if load:
                    for size in range(3):
                        for increment in range(2):
                            instruction = 0xf4a20c00 | d_bits | (structures - 1) << 8 | size << 6 | increment << 5 | wb
                            decoded = list(decoder.disasm(instruction.to_bytes(4, "little"), 0x1000))
                            if len(decoded) == 1 and decoded[0].mnemonic.startswith("vld"):
                                instructions.add(instruction)

rows, rejected = [], []
for instruction in sorted(instructions):
    cpu = Uc(UC_ARCH_ARM, UC_MODE_ARM)
    cpu.mem_map(0x1000, 0x5000)
    cpu.mem_write(0x1000, instruction.to_bytes(4, "little"))
    cpu.mem_write(0x4000, bytes((i * 7 + 3) & 255 for i in range(128)))
    cpu.reg_write(UC_ARM_REG_FPEXC, 1 << 30)
    cpu.reg_write(UC_ARM_REG_R2, 0x4000)
    cpu.reg_write(UC_ARM_REG_R3, 37)
    for register in range(32):
        cpu.reg_write(UC_ARM_REG_D0 + register, int.from_bytes(bytes(((register * 8 + i) * 11 + 9) & 255 for i in range(8)), "little"))
    try:
        cpu.emu_start(0x1000, 0x1004, count=1)
    except UcError:
        rejected.append(instruction)
        continue
    d = ((instruction >> 12) & 15) | ((instruction >> 18) & 16)
    values = [cpu.reg_read(UC_ARM_REG_D0 + d + i) for i in range(8)]
    memory = bytes(cpu.mem_read(0x4000, 64))
    values_hex = ", ".join(f"0x{value:016x}" for value in values)
    memory_hex = ", ".join(f"0x{int.from_bytes(memory[i:i+8], 'little'):016x}" for i in range(0, 64, 8))
    rows.append(f"    (0x{instruction:08x}, [{values_hex}], [{memory_hex}], 0x{cpu.reg_read(UC_ARM_REG_R2):08x}),")
target = Path(__file__).resolve().parents[1] / "tests/cpu-harness/src/memory_families_oracle.inc"
target.write_text("// Independent Unicorn 2.1.4 ARM expectations. Generator: scripts/generate_neon_memory_oracle.py\n&[\n" + "\n".join(rows) + "\n]\n", encoding="utf-8")
print(f"Generated {len(rows)} memory cases; rejected {len(rejected)} reserved/unpredictable templates")
if rejected:
    print([f"{value:08x}" for value in rejected])
