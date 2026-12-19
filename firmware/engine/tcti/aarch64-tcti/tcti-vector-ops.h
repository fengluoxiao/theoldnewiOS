/* SPDX-License-Identifier: GPL-2.0-or-later */
#ifndef TCTI_VECTOR_OPS_H
#define TCTI_VECTOR_OPS_H

#include <stdint.h>

typedef enum TctiVectorOpcode {
    TCTI_VEC_MOV = 1,
    TCTI_VEC_DUP,
    TCTI_VEC_DUP_MEM,
    TCTI_VEC_LOAD,
    TCTI_VEC_STORE,
    TCTI_VEC_ADD,
    TCTI_VEC_SUB,
    TCTI_VEC_AND,
    TCTI_VEC_OR,
    TCTI_VEC_XOR,
    TCTI_VEC_CMP,
    TCTI_VEC_NOT,
    TCTI_VEC_NEG,
    TCTI_VEC_ABS,
    TCTI_VEC_ANDC,
    TCTI_VEC_ORC,
    TCTI_VEC_NAND,
    TCTI_VEC_NOR,
    TCTI_VEC_EQV,
    TCTI_VEC_MUL,
    TCTI_VEC_SHLI,
    TCTI_VEC_SHRI,
    TCTI_VEC_SARI,
    TCTI_VEC_SHLS,
    TCTI_VEC_SHRS,
    TCTI_VEC_SARS,
    TCTI_VEC_SHLV,
    TCTI_VEC_SHRV,
    TCTI_VEC_SARV,
    TCTI_VEC_ROTLI,
    TCTI_VEC_ROTLS,
    TCTI_VEC_ROTLV,
    TCTI_VEC_ROTRV,
    TCTI_VEC_SSADD,
    TCTI_VEC_USADD,
    TCTI_VEC_SSSUB,
    TCTI_VEC_USSUB,
    TCTI_VEC_SMIN,
    TCTI_VEC_UMIN,
    TCTI_VEC_SMAX,
    TCTI_VEC_UMAX,
    TCTI_VEC_BITSEL,
    TCTI_VEC_CMPSEL
} TctiVectorOpcode;

typedef enum TctiVectorCond {
    TCTI_VEC_COND_EQ = 0,
    TCTI_VEC_COND_NE,
    TCTI_VEC_COND_LT,
    TCTI_VEC_COND_GE,
    TCTI_VEC_COND_LE,
    TCTI_VEC_COND_GT,
    TCTI_VEC_COND_LTU,
    TCTI_VEC_COND_GEU,
    TCTI_VEC_COND_LEU,
    TCTI_VEC_COND_GTU,
    TCTI_VEC_COND_NEVER,
    TCTI_VEC_COND_ALWAYS,
    TCTI_VEC_COND_TSTEQ,
    TCTI_VEC_COND_TSTNE
} TctiVectorCond;

/* Apply one 64-bit TCG vector operation. Arguments follow the TCG opcode's
 * input order with the destination omitted. Element size is log2(bytes). */
uint64_t tcti_vector_apply(uint32_t opcode, uint32_t vece,
                           const uint64_t args[5]);

#endif

