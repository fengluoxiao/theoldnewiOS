/* GPL-2.0-or-later. Extra app ABI; no executable code generation. */
#include "qemu/osdep.h"
#include "qemu-ios-ui.h"

#ifndef CONFIG_TCG_INTERPRETER
#error This application requires the interpreter backend
#endif

int onios_interpreter(void) { return 1; }
