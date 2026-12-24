/* SPDX-License-Identifier: GPL-2.0-or-later */
#ifndef ONFW_J120_PERIPHERAL_PROBE_H
#define ONFW_J120_PERIPHERAL_PROBE_H

#include "hw/boards.h"
#include "qapi/error.h"

#define J120_PROBE_NATIVE_SUCCESS \
    "J120 peripheral fixture: PASS (QOM/MMIO/UART/I2C/AIC/AIC1/WDT/reset)"

/* Requires a realized j120-peripheral-probe machine and the BQL. */
bool j120_probe_run_native_fixture(MachineState *machine, Error **errp);
bool j120_probe_native_fixture_test(MachineState *machine, Error **errp);
const char *j120_probe_native_fixture_success_marker(void);

#endif
