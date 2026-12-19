/* SPDX-License-Identifier: GPL-2.0-or-later */
#include "tcti-vector-ops.h"
int tcg_can_emit_vec_op(TCGOpcode opc, TCGType type, unsigned vece)
{
    (void)opc;
    if (type == TCG_TYPE_V64 && vece <= MO_64) return -1;
    return 0;
}

static bool tcg_out_dup_vec(TCGContext *s, TCGType type, unsigned vece,
                            TCGReg dst, TCGReg src)
{
    (void)s; (void)type; (void)vece; (void)dst; (void)src;
    return false;
}

static bool tcg_out_dupm_vec(TCGContext *s, TCGType type, unsigned vece,
                             TCGReg dst, TCGReg base, intptr_t offset)
{
    (void)s; (void)type; (void)vece; (void)dst; (void)base; (void)offset;
    return false;
}

static void tcg_out_dupi_vec(TCGContext *s, TCGType type, unsigned vece,
                             TCGReg dst, int64_t value)
{
    (void)s; (void)type; (void)vece; (void)dst; (void)value;
    g_error("TCTI vector immediate bypassed scalar helper lowering");
}

static void tcg_out_vec_op(TCGContext *s, TCGOpcode opc,
                           unsigned vecl, unsigned vece,
                           const TCGArg args[TCG_MAX_OP_ARGS],
                           const int const_args[TCG_MAX_OP_ARGS])
{
    (void)s; (void)vecl; (void)vece; (void)args; (void)const_args;
    g_error("TCTI vector lowering leak: %s", tcg_op_defs[opc].name);
}


