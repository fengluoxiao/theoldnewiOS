/* SPDX-License-Identifier: GPL-2.0-or-later */
/* QEMU 11 capabilities for the no-JIT scalar TCTI vector expansion. */
#ifndef TCG_TARGET_HAS_H
#define TCG_TARGET_HAS_H

#define TCG_TARGET_HAS_extr_i64_i32     1
#define TCG_TARGET_HAS_qemu_ldst_i128   0
#define TCG_TARGET_HAS_tst              0

/* V64 temporaries share the scalar 64-bit register file. Every vector op is
 * expanded before register allocation into scalar TCG helper calls. V128 and
 * V256 are intentionally left to generic gvec chunking/helpers. */
#define TCG_TARGET_HAS_v64              1
#define TCG_TARGET_HAS_v128             0
#define TCG_TARGET_HAS_v256             0

#define TCG_TARGET_HAS_abs_vec           0
#define TCG_TARGET_HAS_neg_vec           0
#define TCG_TARGET_HAS_not_vec           0
#define TCG_TARGET_HAS_andc_vec          0
#define TCG_TARGET_HAS_orc_vec           0
#define TCG_TARGET_HAS_nand_vec          0
#define TCG_TARGET_HAS_nor_vec           0
#define TCG_TARGET_HAS_eqv_vec           0
#define TCG_TARGET_HAS_roti_vec          0
#define TCG_TARGET_HAS_rots_vec          0
#define TCG_TARGET_HAS_rotv_vec          0
#define TCG_TARGET_HAS_shi_vec            0
#define TCG_TARGET_HAS_shs_vec            0
#define TCG_TARGET_HAS_shv_vec            0
#define TCG_TARGET_HAS_mul_vec            0
#define TCG_TARGET_HAS_sat_vec            0
#define TCG_TARGET_HAS_minmax_vec         0
#define TCG_TARGET_HAS_bitsel_vec         0
#define TCG_TARGET_HAS_cmpsel_vec         0
#define TCG_TARGET_HAS_tst_vec            0

#define TCG_TARGET_extract_valid(type, ofs, len)   0
#define TCG_TARGET_sextract_valid(type, ofs, len)  0
#define TCG_TARGET_deposit_valid(type, ofs, len)   0

#endif
