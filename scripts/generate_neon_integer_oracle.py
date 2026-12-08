#!/usr/bin/env python3
"""Offline test-data generation only: pip install unicorn==2.1.4 capstone==5.0.9.

Neither dependency is built into or used by the delivered interpreter.
"""
from pathlib import Path
from capstone import Cs, CS_ARCH_ARM, CS_MODE_ARM
from unicorn import Uc, UC_ARCH_ARM, UC_MODE_ARM
from unicorn.arm_const import UC_ARM_REG_FPEXC, UC_ARM_REG_FPSCR, UC_ARM_REG_D0

PATTERN = [0x80000000, 0x7fffffff, 0xffffffff, 0x01020304,
           0x807fff01, 0x3f800000, 0x7fc12345, 0x7f812345,
           0x00000001, 0x80000001, 0x7f800000, 0xff800000,
           0, 0x80008000, 0x7fff7fff, 0xfedcba98]
decoder = Cs(CS_ARCH_ARM, CS_MODE_ARM)
cases = {}


def regs(rd, rn, rm):
    return ((rd & 15) << 12) | ((rd >> 4) << 22) | ((rn & 15) << 16) | ((rn >> 4) << 7) | (rm & 15) | ((rm >> 4) << 5)


def add(instruction, prefix):
    decoded = list(decoder.disasm(instruction.to_bytes(4, "little"), 0x1000))
    if len(decoded) != 1 or not decoded[0].mnemonic.startswith(prefix):
        raise ValueError(f"Invalid template {instruction:08x}: {[(i.mnemonic, i.op_str) for i in decoded]}, wanted {prefix}")
    cases[instruction] = decoded[0].mnemonic


for size in range(3):
    for unsigned in range(2):
        for op, prefix in [(0, "vaddl"), (1, "vaddw"), (2, "vsubl"), (3, "vsubw"), (8, "vmlal"), (10, "vmlsl"), (12, "vmull")]:
            for rd, rn, rm in [(18, 4, 10), (4, 4, 10), (10, 4, 10), (26, 28, 31)]:
                add(0xf2800000 | unsigned << 24 | size << 20 | op << 8 | regs(rd, rn, rm), prefix)
        for quad in range(2):
            for op, prefix in [(0, "vhadd"), (1, "vrhadd"), (2, "vhsub")]:
                for rd, rn, rm in [(18, 4, 10), (4, 4, 10), (10, 4, 10), (26, 28, 30)]:
                    add(0xf2000000 | unsigned << 24 | size << 20 | op << 8 | quad << 6 | regs(rd, rn, rm), prefix)
    for rd, rn, rm in [(19, 5, 11), (5, 5, 11), (11, 5, 11), (26, 28, 31)]:
        add(0xf2000b10 | size << 20 | regs(rd, rn, rm), "vpadd")
    width = 8 << size
    for shift in sorted({1, width // 2, width}):
        imm = 2 * width - shift
        for unsigned in range(2):
            for rounding in range(2):
                for op, prefix in [(8, ("vqrshrun" if rounding else "vqshrun") if unsigned else ("vrshrn" if rounding else "vshrn")), (9, "vqrshrn" if rounding else "vqshrn")]:
                    for rd, rm in [(18, 4), (4, 4), (5, 4), (31, 28)]:
                        add(0xf2800010 | unsigned << 24 | imm << 16 | op << 8 | rounding << 6 | regs(rd, 0, rm), prefix)

for size in [1, 2]:
    for quad in range(2):
        for op, prefix in [(0, "vmla"), (4, "vmls"), (8, "vmul")]:
            for scalar_lane in range(4 if size == 1 else 2):
                scalar_bits = ((scalar_lane >> 1) << 5 | (scalar_lane & 1) << 3) if size == 1 else scalar_lane << 5
                for rd, rn, scalar_reg in [(18, 4, 3), (4, 4, 3), (2, 4, 3), (26, 28, 7)]:
                    add(0xf2800040 | quad << 24 | size << 20 | op << 8 | regs(rd, rn, 0) | scalar_reg | scalar_bits, prefix)

for quad in range(2):
    for rd, rm in [(18, 4), (4, 4), (26, 28)]:
        add(0xf3b00580 | quad << 6 | regs(rd, 0, rm), "vmvn")
    for unsigned, greater, absolute, prefix in [(0, 0, 0, "vceq"), (1, 0, 0, "vcge"), (1, 1, 0, "vcgt"), (1, 0, 1, "vacge"), (1, 1, 1, "vacgt")]:
        for rd, rn, rm in [(18, 4, 10), (4, 4, 10), (10, 4, 10), (26, 28, 30)]:
            add(0xf2000e00 | unsigned << 24 | greater << 21 | absolute << 4 | quad << 6 | regs(rd, rn, rm), prefix)

rows = []
for instruction, mnemonic in cases.items():
    rd = ((instruction >> 12) & 15) | ((instruction >> 18) & 16)
    for seed in [0, 1, 4, 7]:
        cpu = Uc(UC_ARCH_ARM, UC_MODE_ARM)
        cpu.mem_map(0x1000, 4096)
        cpu.mem_write(0x1000, instruction.to_bytes(4, "little"))
        cpu.reg_write(UC_ARM_REG_FPEXC, 1 << 30)
        cpu.reg_write(UC_ARM_REG_FPSCR, 0x10 | ((seed & 1) << 27))
        for register in range(32):
            lo = PATTERN[(register * 10 + seed) % 16]
            hi = PATTERN[(register * 10 + 5 + seed) % 16]
            cpu.reg_write(UC_ARM_REG_D0 + register, lo | hi << 32)
        cpu.emu_start(0x1000, 0x1004, count=1)
        expected = [cpu.reg_read(UC_ARM_REG_D0 + rd + i) if rd + i < 32 else 0 for i in range(2)]
        fpscr = cpu.reg_read(UC_ARM_REG_FPSCR)
        rows.append(f"    (0x{instruction:08x}, {seed}, [0x{expected[0]:016x}, 0x{expected[1]:016x}], 0x{fpscr:08x}), // {mnemonic}")
target = Path(__file__).resolve().parents[1] / "tests/cpu-harness/src/integer_families_oracle.inc"
target.write_text("// Independent Unicorn 2.1.4 ARM expectations. Generator: scripts/generate_neon_integer_oracle.py\n&[\n" + "\n".join(rows) + "\n]\n", encoding="utf-8")
print(f"Generated {len(rows)} cases across {len(cases)} encodings")
