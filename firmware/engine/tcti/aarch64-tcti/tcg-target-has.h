/* SPDX-License-Identifier: GPL-2.0-or-later */
/* QEMU 11 target capabilities for the pinned scalar TCTI backend. */
#ifndef TCG_TARGET_HAS_H
#define TCG_TARGET_HAS_H

#define TCG_TARGET_HAS_extr_i64_i32     0
#define TCG_TARGET_HAS_qemu_ldst_i128   0
#define TCG_TARGET_HAS_tst              1

#define TCG_TARGET_extract_valid(type, ofs, len)   1
#define TCG_TARGET_sextract_valid(type, ofs, len)  1
#define TCG_TARGET_deposit_valid(type, ofs, len)   1

/* No vector capability is declared: QEMU expands vector operations into
 * the scalar operations implemented by TCTI. */
#endif
