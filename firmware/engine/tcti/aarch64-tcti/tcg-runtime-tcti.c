/* SPDX-License-Identifier: GPL-2.0-or-later */
#include "qemu/osdep.h"
#include "exec/helper-proto.h"
#include "tcti-vector-ops.h"

uint64_t HELPER(tcti_vec_op)(uint64_t a0, uint64_t a1, uint64_t a2,
                             uint64_t a3, uint64_t a4, uint64_t meta)
{
    uint64_t args[5] = {a0, a1, a2, a3, a4};
    uint32_t opcode = (uint32_t)(meta & 0xff);
    uint32_t vece = (uint32_t)((meta >> 8) & 0xff);
    return tcti_vector_apply(opcode, vece, args);
}

