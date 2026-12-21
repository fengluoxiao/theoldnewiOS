/* Compile-only checks against the pinned project's real public wire headers.
 * No copied request types, host stubs, guest execution, or linker inputs. */
#include <stdbool.h>
#include <stddef.h>
#include <stdint.h>

/* These are the headers' own standalone/public inclusion modes. */
#define OUT_OF_TREE_BUILD 1
#include "hw/arm/guest-services/general.h"
#include "hw/arm/guest-services/gles.h"
enum { FW_GLES_HELLO_ENUM = QC_GLES_HELLO };
#define GUEST_PKG_CORE_ONLY 1
#include "hw/arm/guest-package.h"
#include "qemu-ios-ui.h"

#define FW_EQ(value, expected) _Static_assert((value) == (expected), #value)
FW_EQ(sizeof(qemu_call_number_t), 4);
FW_EQ(sizeof(qc_gles_args_t), 32);
FW_EQ(_Alignof(qc_gles_args_t), 1);
FW_EQ(offsetof(qc_gles_args_t, slot), 0);
FW_EQ(offsetof(qc_gles_args_t, ctx), 4);
FW_EQ(offsetof(qc_gles_args_t, argc), 8);
FW_EQ(offsetof(qc_gles_args_t, spill), 12);
FW_EQ(offsetof(qc_gles_args_t, args), 16);
FW_EQ(sizeof(((qc_gles_args_t *)0)->args), 16);
FW_EQ(QC_GLES_INLINE_ARGS, 4);

FW_EQ(sizeof(qemu_call_t), 52);
FW_EQ(_Alignof(qemu_call_t), 1);
FW_EQ(sizeof(((qemu_call_t *)0)->args), 32);
FW_EQ(offsetof(qemu_call_t, call_number), 0);
FW_EQ(offsetof(qemu_call_t, args), 4);
FW_EQ(offsetof(qemu_call_t, args.gles.slot), 4);
FW_EQ(offsetof(qemu_call_t, args.gles.ctx), 8);
FW_EQ(offsetof(qemu_call_t, args.gles.argc), 12);
FW_EQ(offsetof(qemu_call_t, args.gles.spill), 16);
FW_EQ(offsetof(qemu_call_t, args.gles.args), 20);
FW_EQ(offsetof(qemu_call_t, retval), 36);
FW_EQ(sizeof(((qemu_call_t *)0)->retval), 8);
FW_EQ(offsetof(qemu_call_t, error), 44);
FW_EQ(sizeof(((qemu_call_t *)0)->error), 8);
FW_EQ(sizeof(qc_ag_args_t), 20);
FW_EQ(offsetof(qc_ag_args_t, buffer_guest_ptr), 0);
FW_EQ(offsetof(qc_ag_args_t, offset), 4);
FW_EQ(offsetof(qc_ag_args_t, length), 8);
FW_EQ(offsetof(qc_ag_args_t, token), 12);
FW_EQ(offsetof(qemu_call_t, args.ag.offset), 8);
FW_EQ(offsetof(qemu_call_t, args.ag.token), 16);

FW_EQ(QC_GLES, 0x140);
FW_EQ(QC_GLES_PING, 0x141);
FW_EQ(QC_GLES_PING_MAGIC, INT64_C(0x6a17c0de));
FW_EQ(FW_GLES_HELLO_ENUM, 0x142);
FW_EQ(FW_GLES_HELLO_ENUM, QC_GLES_HELLO);
FW_EQ(GUEST_GLES_PROTO, 1);
FW_EQ(GLES_NAMES_VERSION, 0xf31a2b68u);
FW_EQ(GLES_HELLO_VERBOSE, 0x100);
FW_EQ(GLES_HELLO_DEBUG, 0x200);
FW_EQ(GLES_ID_MAX, 948);

/* Values come from gles-names.h; old offset comments are not the wire ids. */
FW_EQ(GLES_SLOT_CLEAR, 10);
FW_EQ(GLES_SLOT_CLEAR_COLOR, 12);
FW_EQ(GLES_SLOT_DISABLE, 63);
FW_EQ(GLES_SLOT_FINISH, 89);
FW_EQ(GLES_SLOT_GET_ERROR, 102);
FW_EQ(GLES_ID_glReadPixels, 237);
FW_EQ(GLES_SLOT_SCISSOR, 251);
FW_EQ(GLES_SLOT_VIEWPORT, 335);
FW_EQ(GLES_OP_BASE, 0x1000);
FW_EQ(GLES_OP_PRESENT, 0x1000);
FW_EQ(GLES_OP_PRESENT_SURFACE, 0x1001);
FW_EQ(GLES_OP_LOG, 0x1002);
FW_EQ(GLES_OP_BIND_SURFACE, 0x1003);
FW_EQ(GLES_OP_NEW_SHAREGROUP, 0x1004);
FW_EQ(GLES_OP_DELETE_SHAREGROUP, 0x1005);
FW_EQ(GLES_OP_NEW_CONTEXT, 0x1006);
FW_EQ(GLES_OP_DELETE_CONTEXT, 0x1007);
FW_EQ(GLES_OP_DRAWABLE_STORAGE, 0x1008);
FW_EQ(GLES_OP_BATCH, 0x1009);
FW_EQ(GLES_OP_CAPABILITIES, 0x100a);
FW_EQ(GLES_OP_SET_ERROR, 0x100b);
FW_EQ(GLES_OP_OWNERS, 0x100c);
FW_EQ(GLES_SURFACE_BGRA32, 0x42475241);
FW_EQ(GLES_SURFACE_RGBA32, 0x52474241);
FW_EQ(GLES_SURFACE_RGB565, 0x4c353635);

_Static_assert(_Generic(&qemu_ios_set_foreground,
                       void (*)(bool): 1, default: 0),
               "qemu_ios_set_foreground must take exactly one bool");
#undef FW_EQ
