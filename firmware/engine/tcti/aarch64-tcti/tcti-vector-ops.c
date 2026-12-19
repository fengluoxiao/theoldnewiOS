/* SPDX-License-Identifier: GPL-2.0-or-later */
#include "tcti-vector-ops.h"

#include <limits.h>
#include <stddef.h>
#include <stdlib.h>
#include <stdbool.h>
#include <string.h>

static uint32_t lane_bits(uint32_t vece)
{
    return 8u << vece;
}

static uint64_t lane_mask(uint32_t bits)
{
    return bits == 64 ? UINT64_MAX : ((UINT64_C(1) << bits) - 1);
}

static uint64_t lane_get(uint64_t value, uint32_t index, uint32_t bits)
{
    uint32_t shift = index * bits;
    return (value >> shift) & lane_mask(bits);
}

static int64_t signed_lane(uint64_t value, uint32_t bits)
{
    uint64_t mask = lane_mask(bits);
    value &= mask;
    if (bits == 64) {
        return (int64_t)value;
    }
    if (value & (UINT64_C(1) << (bits - 1))) {
        value |= ~mask;
    }
    return (int64_t)value;
}

static uint64_t lane_pack(uint64_t result, uint64_t lane,
                          uint32_t index, uint32_t bits)
{
    uint32_t shift = index * bits;
    uint64_t mask = lane_mask(bits) << shift;
    return (result & ~mask) | ((lane << shift) & mask);
}

static bool condition(uint64_t a, uint64_t b, uint32_t bits, uint32_t cond)
{
    uint64_t mask = lane_mask(bits);
    int64_t sa = signed_lane(a, bits);
    int64_t sb = signed_lane(b, bits);

    switch (cond) {
    case TCTI_VEC_COND_EQ: return (a & mask) == (b & mask);
    case TCTI_VEC_COND_NE: return (a & mask) != (b & mask);
    case TCTI_VEC_COND_LT: return sa < sb;
    case TCTI_VEC_COND_GE: return sa >= sb;
    case TCTI_VEC_COND_LE: return sa <= sb;
    case TCTI_VEC_COND_GT: return sa > sb;
    case TCTI_VEC_COND_LTU: return (a & mask) < (b & mask);
    case TCTI_VEC_COND_GEU: return (a & mask) >= (b & mask);
    case TCTI_VEC_COND_LEU: return (a & mask) <= (b & mask);
    case TCTI_VEC_COND_GTU: return (a & mask) > (b & mask);
    case TCTI_VEC_COND_NEVER: return false;
    case TCTI_VEC_COND_ALWAYS: return true;
    case TCTI_VEC_COND_TSTEQ: return ((a & b) & mask) == 0;
    case TCTI_VEC_COND_TSTNE: return ((a & b) & mask) != 0;
    default: return false;
    }
}

static uint64_t arithmetic_shift_right(uint64_t value, uint32_t count,
                                       uint32_t bits)
{
    uint64_t mask = lane_mask(bits);
    value &= mask;
    if (!count) return value;
    if (count >= bits) {
        return value & (UINT64_C(1) << (bits - 1)) ? mask : 0;
    }
    value >>= count;
    if ((value & (UINT64_C(1) << (bits - count - 1))) &&
        (lane_mask(bits) & (UINT64_C(1) << (bits - 1)))) {
        value |= mask ^ ((UINT64_C(1) << (bits - count)) - 1);
    }
    return value & mask;
}
static uint64_t shift_lane(uint64_t value, int64_t amount, uint32_t bits,
                           bool arithmetic, bool rotate)
{
    uint64_t mask = lane_mask(bits);
    value &= mask;
    if (rotate) {
        uint32_t count = (uint32_t)((uint64_t)amount % bits);
        if (!count) return value;
        return ((value << count) | (value >> (bits - count))) & mask;
    }
    if (amount < 0) {
        uint64_t count = (uint64_t)(-(amount + 1)) + 1;
        if (count >= bits) {
            return arithmetic && (value & (UINT64_C(1) << (bits - 1))) ? mask : 0;
        }
        if (arithmetic) {
            return arithmetic_shift_right(value, (uint32_t)count, bits);
        }
        return value >> count;
    }
    if ((uint64_t)amount >= bits) {
        return 0;
    }
    return (value << amount) & mask;
}

static uint64_t signed_saturating_add(uint64_t a, uint64_t b, uint32_t bits)
{
    int64_t x = signed_lane(a, bits);
    int64_t y = signed_lane(b, bits);
    int64_t min = bits == 64 ? INT64_MIN : -(INT64_C(1) << (bits - 1));
    int64_t max = bits == 64 ? INT64_MAX : ((INT64_C(1) << (bits - 1)) - 1);
    if (y > 0 && x > max - y) return (uint64_t)max & lane_mask(bits);
    if (y < 0 && x < min - y) return (uint64_t)min & lane_mask(bits);
    return (uint64_t)(x + y) & lane_mask(bits);
}

static uint64_t signed_saturating_sub(uint64_t a, uint64_t b, uint32_t bits)
{
    int64_t x = signed_lane(a, bits);
    int64_t y = signed_lane(b, bits);
    int64_t min = bits == 64 ? INT64_MIN : -(INT64_C(1) << (bits - 1));
    int64_t max = bits == 64 ? INT64_MAX : ((INT64_C(1) << (bits - 1)) - 1);
    if (y < 0 && x > max + y) return (uint64_t)max & lane_mask(bits);
    if (y > 0 && x < min + y) return (uint64_t)min & lane_mask(bits);
    return (uint64_t)(x - y) & lane_mask(bits);
}

static uint64_t apply_lane(uint32_t op, uint32_t bits, const uint64_t a[5],
                           uint32_t lane)
{
    uint64_t mask = lane_mask(bits);
    uint64_t x = lane_get(a[0], lane, bits) & mask;
    uint64_t y = lane_get(a[1], lane, bits) & mask;
    uint64_t z = lane_get(a[2], lane, bits) & mask;
    uint64_t w = lane_get(a[3], lane, bits) & mask;
    int64_t sx = signed_lane(x, bits);
    int64_t sy = signed_lane(y, bits);
    uint64_t count;

    switch (op) {
    case TCTI_VEC_ADD: return (x + y) & mask;
    case TCTI_VEC_SUB: return (x - y) & mask;
    case TCTI_VEC_AND: return x & y;
    case TCTI_VEC_OR: return x | y;
    case TCTI_VEC_XOR: return x ^ y;
    case TCTI_VEC_NOT: return (~x) & mask;
    case TCTI_VEC_NEG: return (UINT64_C(0) - x) & mask;
    case TCTI_VEC_ABS: return sx < 0 ? (UINT64_C(0) - x) & mask : x;
    case TCTI_VEC_ANDC: return x & ~y & mask;
    case TCTI_VEC_ORC: return x | (~y & mask);
    case TCTI_VEC_NAND: return ~(x & y) & mask;
    case TCTI_VEC_NOR: return ~(x | y) & mask;
    case TCTI_VEC_EQV: return ~(x ^ y) & mask;
    case TCTI_VEC_MUL: return (x * y) & mask;
    case TCTI_VEC_CMP:
        return condition(x, y, bits, (uint32_t)a[2]) ? mask : 0;
    case TCTI_VEC_SHLI:
        return shift_lane(x, (int64_t)a[1], bits, false, false);
    case TCTI_VEC_SHRI:
        count = a[1];
        return count >= bits ? 0 : x >> count;
    case TCTI_VEC_SARI:
        count = a[1];
        if (count >= bits) return sx < 0 ? mask : 0;
        return arithmetic_shift_right(x, (uint32_t)count, bits);
    case TCTI_VEC_SHLS:
        return shift_lane(x, (int32_t)a[1], bits, false, false);
    case TCTI_VEC_SHRS:
        count = (uint32_t)a[1];
        return count >= bits ? 0 : x >> count;
    case TCTI_VEC_SARS:
        count = (uint32_t)a[1];
        if (count >= bits) return sx < 0 ? mask : 0;
        return arithmetic_shift_right(x, (uint32_t)count, bits);
    case TCTI_VEC_SHLV:
        return shift_lane(x, signed_lane(y, bits), bits, false, false);
    case TCTI_VEC_SHRV:
        count = y;
        return count >= bits ? 0 : x >> count;
    case TCTI_VEC_SARV:
        count = y;
        if (count >= bits) return sx < 0 ? mask : 0;
        return arithmetic_shift_right(x, (uint32_t)count, bits);
    case TCTI_VEC_ROTLI:
        return shift_lane(x, (int64_t)a[1], bits, false, true);
    case TCTI_VEC_ROTLS:
        return shift_lane(x, (int32_t)a[1], bits, false, true);
    case TCTI_VEC_ROTLV:
    case TCTI_VEC_ROTRV: {
        uint32_t count = (uint32_t)signed_lane(y, bits) & (bits - 1);
        if (op == TCTI_VEC_ROTRV && count) count = bits - count;
        return shift_lane(x, count, bits, false, true);
    }
    case TCTI_VEC_SSADD: return signed_saturating_add(x, y, bits);
    case TCTI_VEC_USADD: return x > mask - y ? mask : x + y;
    case TCTI_VEC_SSSUB: return signed_saturating_sub(x, y, bits);
    case TCTI_VEC_USSUB: return x < y ? 0 : x - y;
    case TCTI_VEC_SMIN: return sx < sy ? x : y;
    case TCTI_VEC_UMIN: return x < y ? x : y;
    case TCTI_VEC_SMAX: return sx > sy ? x : y;
    case TCTI_VEC_UMAX: return x > y ? x : y;
    case TCTI_VEC_BITSEL: return (x & y) | (~x & z & mask);
    case TCTI_VEC_CMPSEL:
        return condition(x, y, bits, (uint32_t)a[4]) ? z : w;
    default:
        abort();
    }
}

uint64_t tcti_vector_apply(uint32_t opcode, uint32_t vece,
                           const uint64_t args[5])
{
    uint32_t bits, count;
    uint64_t result = 0;

    if (opcode == TCTI_VEC_MOV) return args[0];
    if (vece > 3) return 0;
    bits = lane_bits(vece);
    if (opcode == TCTI_VEC_DUP) {
        uint64_t lane = args[0] & lane_mask(bits);
        for (count = 0; count < 64 / bits; count++) {
            result = lane_pack(result, lane, count, bits);
        }
        return result;
    }
    if (opcode == TCTI_VEC_LOAD) {
        const uint8_t *base = (const uint8_t *)(uintptr_t)args[0];
        const void *address = base + (intptr_t)args[1];
        memcpy(&result, address, sizeof(result));
        return result;
    }
    if (opcode == TCTI_VEC_STORE) {
        uint8_t *base = (uint8_t *)(uintptr_t)args[1];
        void *address = base + (intptr_t)args[2];
        result = args[0];
        memcpy(address, &result, sizeof(result));
        return 0;
    }
    if (opcode == TCTI_VEC_DUP_MEM) {
        const uint8_t *base = (const uint8_t *)(uintptr_t)args[0];
        const void *address = base + (intptr_t)args[1];
        uint64_t lane = 0;
        memcpy(&lane, address, bits / 8);
        for (count = 0; count < 64 / bits; count++) {
            result = lane_pack(result, lane, count, bits);
        }
        return result;
    }
    if (opcode == TCTI_VEC_CMPSEL) {
        /* The final comparison condition is shared by all lanes. */
        uint32_t cond = (uint32_t)args[4];
        for (count = 0; count < 64 / bits; count++) {
            bool select = condition(lane_get(args[0], count, bits),
                                    lane_get(args[1], count, bits), bits, cond);
            uint64_t yes = lane_get(args[2], count, bits);
            uint64_t no = lane_get(args[3], count, bits);
            result = lane_pack(result, select ? yes : no, count, bits);
        }
        return result;
    }
    if (opcode == TCTI_VEC_CMP) {
        uint32_t cond = (uint32_t)args[2];
        for (count = 0; count < 64 / bits; count++) {
            uint64_t a = lane_get(args[0], count, bits);
            uint64_t b = lane_get(args[1], count, bits);
            result = lane_pack(result, condition(a, b, bits, cond) ? lane_mask(bits) : 0,
                               count, bits);
        }
        return result;
    }
    if (opcode >= TCTI_VEC_SHLI && opcode <= TCTI_VEC_ROTRV) {
        for (count = 0; count < 64 / bits; count++) {
            result = lane_pack(result, apply_lane(opcode, bits, args, count), count, bits);
        }
        return result;
    }
    for (count = 0; count < 64 / bits; count++) {
        result = lane_pack(result, apply_lane(opcode, bits, args, count), count, bits);
    }
    return result;
}






