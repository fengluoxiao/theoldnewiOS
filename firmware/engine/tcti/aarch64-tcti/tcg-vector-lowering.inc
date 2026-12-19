/* SPDX-License-Identifier: GPL-2.0-or-later */
#include "tcg/tcg-op-common.h"
#include "tcg/helper-info.h"
#include "tcti-vector-ops.h"

extern TCGHelperInfo helper_info_tcti_vec_op;

static uint32_t tcti_vector_opcode(TCGOpcode opc)
{
    switch (opc) {
    case INDEX_op_mov_vec: return TCTI_VEC_MOV;
    case INDEX_op_dup_vec: return TCTI_VEC_DUP;
    case INDEX_op_dupm_vec: return TCTI_VEC_DUP_MEM;
    case INDEX_op_ld_vec: return TCTI_VEC_LOAD;
    case INDEX_op_st_vec: return TCTI_VEC_STORE;
    case INDEX_op_add_vec: return TCTI_VEC_ADD;
    case INDEX_op_sub_vec: return TCTI_VEC_SUB;
    case INDEX_op_and_vec: return TCTI_VEC_AND;
    case INDEX_op_or_vec: return TCTI_VEC_OR;
    case INDEX_op_xor_vec: return TCTI_VEC_XOR;
    case INDEX_op_cmp_vec: return TCTI_VEC_CMP;
    case INDEX_op_not_vec: return TCTI_VEC_NOT;
    case INDEX_op_neg_vec: return TCTI_VEC_NEG;
    case INDEX_op_abs_vec: return TCTI_VEC_ABS;
    case INDEX_op_andc_vec: return TCTI_VEC_ANDC;
    case INDEX_op_orc_vec: return TCTI_VEC_ORC;
    case INDEX_op_nand_vec: return TCTI_VEC_NAND;
    case INDEX_op_nor_vec: return TCTI_VEC_NOR;
    case INDEX_op_eqv_vec: return TCTI_VEC_EQV;
    case INDEX_op_mul_vec: return TCTI_VEC_MUL;
    case INDEX_op_shli_vec: return TCTI_VEC_SHLI;
    case INDEX_op_shri_vec: return TCTI_VEC_SHRI;
    case INDEX_op_sari_vec: return TCTI_VEC_SARI;
    case INDEX_op_shls_vec: return TCTI_VEC_SHLS;
    case INDEX_op_shrs_vec: return TCTI_VEC_SHRS;
    case INDEX_op_sars_vec: return TCTI_VEC_SARS;
    case INDEX_op_shlv_vec: return TCTI_VEC_SHLV;
    case INDEX_op_shrv_vec: return TCTI_VEC_SHRV;
    case INDEX_op_sarv_vec: return TCTI_VEC_SARV;
    case INDEX_op_rotli_vec: return TCTI_VEC_ROTLI;
    case INDEX_op_rotls_vec: return TCTI_VEC_ROTLS;
    case INDEX_op_rotlv_vec: return TCTI_VEC_ROTLV;
    case INDEX_op_rotrv_vec: return TCTI_VEC_ROTRV;
    case INDEX_op_ssadd_vec: return TCTI_VEC_SSADD;
    case INDEX_op_usadd_vec: return TCTI_VEC_USADD;
    case INDEX_op_sssub_vec: return TCTI_VEC_SSSUB;
    case INDEX_op_ussub_vec: return TCTI_VEC_USSUB;
    case INDEX_op_smin_vec: return TCTI_VEC_SMIN;
    case INDEX_op_umin_vec: return TCTI_VEC_UMIN;
    case INDEX_op_smax_vec: return TCTI_VEC_SMAX;
    case INDEX_op_umax_vec: return TCTI_VEC_UMAX;
    case INDEX_op_bitsel_vec: return TCTI_VEC_BITSEL;
    case INDEX_op_cmpsel_vec: return TCTI_VEC_CMPSEL;
    default: g_assert_not_reached();
    }
}

static uint32_t tcti_vector_condition(TCGCond cond)
{
    switch (cond) {
    case TCG_COND_EQ: return TCTI_VEC_COND_EQ;
    case TCG_COND_NE: return TCTI_VEC_COND_NE;
    case TCG_COND_LT: return TCTI_VEC_COND_LT;
    case TCG_COND_GE: return TCTI_VEC_COND_GE;
    case TCG_COND_LE: return TCTI_VEC_COND_LE;
    case TCG_COND_GT: return TCTI_VEC_COND_GT;
    case TCG_COND_LTU: return TCTI_VEC_COND_LTU;
    case TCG_COND_GEU: return TCTI_VEC_COND_GEU;
    case TCG_COND_LEU: return TCTI_VEC_COND_LEU;
    case TCG_COND_GTU: return TCTI_VEC_COND_GTU;
    case TCG_COND_NEVER: return TCTI_VEC_COND_NEVER;
    case TCG_COND_ALWAYS: return TCTI_VEC_COND_ALWAYS;
    case TCG_COND_TSTEQ: return TCTI_VEC_COND_TSTEQ;
    case TCG_COND_TSTNE: return TCTI_VEC_COND_TSTNE;
    default: g_assert_not_reached();
    }
}

static TCGv_i64 tcti_vector_scalar_arg(TCGArg arg, bool is_const,
                                       TCGv_i64 *owned)
{
    TCGTemp *source;
    TCGv_i64 result;
    if (is_const) return tcg_constant_i64((int64_t)arg);
    source = arg_temp(arg);
    switch (source->base_type) {
    case TCG_TYPE_V64:
        result = tcg_temp_new_i64();
        *owned = result;
        tcg_gen_op2(INDEX_op_mov, TCG_TYPE_I64, temp_arg(tcgv_i64_temp(result)),
                    temp_arg(source));
        return result;
    case TCG_TYPE_I32:
        result = tcg_temp_new_i64();
        *owned = result;
        tcg_gen_extu_i32_i64(result, temp_tcgv_i32(source));
        return result;
    case TCG_TYPE_I64:
        return temp_tcgv_i64(source);
    default:
        g_assert_not_reached();
    }
}

void tcg_expand_vec_op(TCGOpcode opc, TCGType type, unsigned vece,
                       TCGArg a0, ...)
{
    TCGArg args[TCG_MAX_OP_ARGS] = { a0 };
    TCGv_i64 call_args[5];
    TCGv_i64 owned[5] = { 0 };
    TCGv_i64 result = tcg_temp_new_i64();
    const TCGOpDef *def = &tcg_op_defs[opc];
    unsigned ninput;
    uint32_t operation;
    va_list ap;

    tcg_debug_assert(type == TCG_TYPE_V64);
    tcg_debug_assert(vece <= MO_64);
    tcg_debug_assert(def->nb_args <= TCG_MAX_OP_ARGS);
    tcg_debug_assert(def->nb_oargs <= 1);
    ninput = def->nb_iargs + def->nb_cargs;
    tcg_debug_assert(ninput <= ARRAY_SIZE(call_args));
    va_start(ap, a0);
    for (unsigned i = 1; i < def->nb_args; i++) args[i] = va_arg(ap, TCGArg);
    va_end(ap);

    operation = tcti_vector_opcode(opc);
    for (unsigned i = 0; i < ARRAY_SIZE(call_args); i++) {
        call_args[i] = tcg_constant_i64(0);
    }
    for (unsigned i = 0; i < ninput; i++) {
        unsigned arg_index = def->nb_oargs + i;
        bool is_const = i >= def->nb_iargs;
        TCGArg value = args[arg_index];
        if ((opc == INDEX_op_cmp_vec && i == ninput - 1) ||
            (opc == INDEX_op_cmpsel_vec && i == ninput - 1)) {
            tcg_debug_assert(is_const);
            value = tcti_vector_condition((TCGCond)value);
            call_args[i] = tcg_constant_i64(value);
        } else {
            call_args[i] = tcti_vector_scalar_arg(value, is_const, &owned[i]);
        }
    }
    tcg_gen_call6(helper_info_tcti_vec_op.func, &helper_info_tcti_vec_op, result,
                  tcgv_i64_temp(call_args[0]), tcgv_i64_temp(call_args[1]),
                  tcgv_i64_temp(call_args[2]), tcgv_i64_temp(call_args[3]),
                  tcgv_i64_temp(call_args[4]),
                  tcgv_i64_temp(tcg_constant_i64(operation | (vece << 8))));
    if (def->nb_oargs) {
        TCGTemp *destination = arg_temp(args[0]);
        tcg_gen_op2(INDEX_op_mov, TCG_TYPE_I64, temp_arg(destination),
                    temp_arg(tcgv_i64_temp(result)));
    }
    for (unsigned i = 0; i < ARRAY_SIZE(owned); i++) {
        if (owned[i]) tcg_temp_free_i64(owned[i]);
    }
    tcg_temp_free_i64(result);
}

