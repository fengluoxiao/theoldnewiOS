/* SPDX-License-Identifier: GPL-2.0-or-later */
/*
 * Test-only J120 peripheral wiring probe.
 *
 * This machine deliberately uses a generic Cortex-A57. It does not load Apple
 * firmware, does not model a T8011 and is never part of a product device
 * configuration. The machine exists to exercise the pinned Apple AIC, Apple
 * S5L UART, separate AIC1 timebase, and Apple WDT through QEMU's real QOM and
 * memory APIs.
 *
 * The opt-in self-test is scheduled as a bottom half after board setup. It
 * leaves all vCPUs stopped (-S), performs no guest execution and reports only
 * peripheral evidence. It must not be used as evidence of an Apple boot chain,
 * SpringBoard or guest input.
 */

#include "qemu/osdep.h"

#include "chardev/char.h"
#include "hw/arm/apple-silicon/dt.h"
#include "hw/arm/apple-silicon/j120-peripheral-probe.h"
#include "hw/boards.h"
#include "hw/char/apple_uart.h"
#include "hw/i2c/apple_i2c.h"
#include "hw/i2c/i2c.h"
#include "hw/intc/apple_aic.h"
#include "hw/intc/apple-aic-timebase.h"
#include "hw/irq.h"
#include "hw/resettable.h"
#include "hw/sysbus.h"
#include "hw/watchdog/apple_wdt.h"
#include "qapi/error.h"
#include "qemu/bswap.h"
#include "qemu/error-report.h"
#include "qemu/main-loop.h"
#include "qemu/module.h"
#include "qemu/units.h"
#include "qemu/timer.h"
#include "system/address-spaces.h"
#include "system/cpu-timers.h"
#include "system/reset.h"
#include "system/replay.h"
#include "system/runstate.h"
#include "system/system.h"
#include "target/arm/cpu.h"
#include "target/arm/cpu-qom.h"
#include "exec/icount.h"

#define J120_PROBE_AIC_BASE       UINT64_C(0x20e100000)
#define J120_PROBE_AIC_SIZE       UINT64_C(0x8000)
#define J120_PROBE_AIC1_BASE      UINT64_C(0x20e108000)
#define J120_PROBE_AIC1_SIZE      UINT64_C(0x1000)
#define J120_PROBE_UART0_BASE     UINT64_C(0x20a0c0000)
#define J120_PROBE_UART0_SIZE     UINT64_C(0x4000)
#define J120_PROBE_UART0_IRQ      216
#define J120_PROBE_AIC_EIRS       10
#define J120_PROBE_TIMEBASE_HZ    24000000
#define J120_PROBE_WDT_BASE       UINT64_C(0x2102b0000)
#define J120_PROBE_WDT_SIZE       UINT64_C(0x4000)
#define J120_PROBE_WDT_SCRATCH    UINT64_C(0x2102b8020)
#define J120_PROBE_WDT_SCRATCH_SIZE UINT64_C(0x4)
#define J120_PROBE_WDT_IRQ        4
#define J120_PROBE_I2C0_BASE      UINT64_C(0x20a110000)
#define J120_PROBE_I2C1_BASE      UINT64_C(0x20a111000)
#define J120_PROBE_I2C2_BASE      UINT64_C(0x20a112000)
#define J120_PROBE_I2C3_BASE      UINT64_C(0x20a113000)
#define J120_PROBE_I2C_SIZE       UINT64_C(0x1000)
#define J120_PROBE_I2C0_IRQ       230
#define J120_PROBE_I2C1_IRQ       231
#define J120_PROBE_I2C2_IRQ       232
#define J120_PROBE_I2C3_IRQ       233
#define J120_PROBE_I2C_COUNT      4
#define J120_WDT_CHIP_TIMER       0x00
#define J120_WDT_CHIP_INTERRUPT   0x08
#define J120_WDT_CHIP_CONTROL     0x0c
#define J120_WDT_CONTROL_IRQ_EN   UINT32_C(1)
#define J120_WDT_CONTROL_IRQ_ACK  UINT32_C(2)
#define J120_WDT_IRQ_THRESHOLD    UINT32_C(24000)
#define J120_WDT_SCRATCH_PATTERN  UINT32_C(0x4a313230)

#define J120_AIC_IACK             0x2004
#define J120_AIC_EIR_DEST(n)      (0x3000 + ((n) * 4))
#define J120_AIC_EIR_MASK_CLR(n)  (0x4180 + ((n) * 4))
#define J120_AIC_EIR_INT_RO(n)    (0x4200 + ((n) * 4))
#define J120_AIC_VECTOR_BANK      (J120_PROBE_UART0_IRQ / 32)
#define J120_AIC_VECTOR_BIT       (UINT32_C(1) << (J120_PROBE_UART0_IRQ & 31))

#define J120_UART_UFCON           0x08
#define J120_UART_UTRSTAT         0x10
#define J120_UART_URXH            0x24
#define J120_UART_RX_READY        UINT32_C(1)
#define J120_UART_FIFO_ENABLE     UINT32_C(1)

/* Apple I2C controller registers and status bits.  These values are the
 * register contract implemented by hw/i2c/apple_i2c.c; the fixture only uses
 * normal MMIO accesses through that device. */
#define J120_I2C_MTXFIFO          0x00
#define J120_I2C_MRXFIFO          0x04
#define J120_I2C_MCNT             0x08
#define J120_I2C_SMSTA            0x14
#define J120_I2C_IMASK            0x18
#define J120_I2C_CTL              0x1c
#define J120_I2C_MTXFIFO_READ     UINT32_C(1 << 10)
#define J120_I2C_MTXFIFO_STOP     UINT32_C(1 << 9)
#define J120_I2C_MTXFIFO_START    UINT32_C(1 << 8)
#define J120_I2C_SMSTA_XIP        UINT32_C(1 << 28)
#define J120_I2C_SMSTA_XEN        UINT32_C(1 << 27)
#define J120_I2C_SMSTA_NAK        UINT32_C(1 << 21)
#define J120_I2C_SMSTA_RX_NOT_EMPTY UINT32_C(1 << 19)
#define J120_I2C_SMSTA_RX_FULL    UINT32_C(1 << 20)
#define J120_I2C_MRR_RESET        UINT32_C(1 << 10)
#define J120_I2C_TEST_ADDRESS     0x50
#define J120_I2C_TEST_NACK_BYTE   UINT8_C(0xee)

#define J120_PROBE_NULL_CHARDEV   "j120-peripheral-probe-uart"

#define TYPE_J120_PERIPHERAL_PROBE MACHINE_TYPE_NAME("j120-peripheral-probe")
#define TYPE_J120_I2C_TEST_SLAVE  "j120-i2c-test-slave"

OBJECT_DECLARE_SIMPLE_TYPE(J120PeripheralProbeState, J120_PERIPHERAL_PROBE)
OBJECT_DECLARE_SIMPLE_TYPE(J120I2CTestSlave, J120_I2C_TEST_SLAVE)

static void j120_probe_machine_reset(MachineState *machine, ResetType type);

struct J120PeripheralProbeState {
    MachineState parent_obj;
    ARMCPU *cpu;
    SysBusDevice *aic;
    DeviceState *aic1;
    DeviceState *uart0;
    SysBusDevice *i2c[J120_PROBE_I2C_COUNT];
    I2CBus *i2c_bus[J120_PROBE_I2C_COUNT];
    SysBusDevice *wdt;
    Chardev *uart_chardev;
    qemu_irq cpu_irq;
    qemu_irq aic_tap_irq;
    AppleDTNode *device_tree;
    QEMUBH *fixture_bh;
    bool fixture_ran;
    bool fixture_passed;
    unsigned int irq_events;
    int irq_level;
};

/* A deliberately tiny, deterministic I2C slave used only by this fixture.
 * It implements the public QEMU I2C slave callbacks and therefore exercises
 * the Apple controller's real bus transaction, ACK/NACK and receive FIFO
 * paths.  It is not a PMU, SEP, power-management device or security model. */
struct J120I2CTestSlave {
    I2CSlave parent_obj;
    uint8_t regs[4];
    uint8_t index;
    bool expect_index;
};

static int j120_i2c_test_slave_event(I2CSlave *i2c, enum i2c_event event)
{
    J120I2CTestSlave *slave = J120_I2C_TEST_SLAVE(i2c);

    switch (event) {
    case I2C_START_SEND:
        /* The first byte of a write selects the register. */
        slave->expect_index = true;
        break;
    case I2C_START_RECV:
        /* A repeated start keeps the register selected by the write phase. */
        slave->expect_index = false;
        break;
    case I2C_FINISH:
    case I2C_NACK:
        break;
    default:
        return -1;
    }
    return 0;
}

static int j120_i2c_test_slave_send(I2CSlave *i2c, uint8_t data)
{
    J120I2CTestSlave *slave = J120_I2C_TEST_SLAVE(i2c);

    if (slave->expect_index) {
        slave->index = data % ARRAY_SIZE(slave->regs);
        slave->expect_index = false;
        return 0;
    }

    /* Returning non-zero is the public QEMU I2C NACK contract.  The magic
     * value is only test stimulus; the controller must expose it in SMSTA. */
    if (data == J120_I2C_TEST_NACK_BYTE) {
        return 1;
    }
    slave->regs[slave->index++ % ARRAY_SIZE(slave->regs)] = data;
    return 0;
}

static uint8_t j120_i2c_test_slave_recv(I2CSlave *i2c)
{
    J120I2CTestSlave *slave = J120_I2C_TEST_SLAVE(i2c);

    return slave->regs[slave->index++ % ARRAY_SIZE(slave->regs)];
}

static void j120_i2c_test_slave_class_init(ObjectClass *oc, const void *data)
{
    I2CSlaveClass *sc = I2C_SLAVE_CLASS(oc);

    (void)data;
    sc->event = j120_i2c_test_slave_event;
    sc->send = j120_i2c_test_slave_send;
    sc->recv = j120_i2c_test_slave_recv;
}

static const TypeInfo j120_i2c_test_slave_typeinfo = {
    .name = TYPE_J120_I2C_TEST_SLAVE,
    .parent = TYPE_I2C_SLAVE,
    .instance_size = sizeof(J120I2CTestSlave),
    .class_init = j120_i2c_test_slave_class_init,
};

static AppleDTNode *j120_probe_make_device_tree(void)
{
    AppleDTNode *root = apple_dt_node_new(NULL, NULL);
    AppleDTNode *armio = apple_dt_node_new(root, "arm-io");
    AppleDTNode *aic = apple_dt_node_new(armio, "aic");
    AppleDTNode *aic_timebase = apple_dt_node_new(armio, "aic-timebase");
    AppleDTNode *uart0 = apple_dt_node_new(armio, "uart0");
    AppleDTNode *wdt = apple_dt_node_new(armio, "wdt");
    AppleDTNode *i2c[J120_PROBE_I2C_COUNT];
    uint64_t aic_reg[] = { 0x0e100000, J120_PROBE_AIC_SIZE };
    uint64_t aic_timebase_reg[] = { 0x0e108000, J120_PROBE_AIC1_SIZE };
    uint64_t uart_reg[] = { 0x0a0c0000, J120_PROBE_UART0_SIZE };
    uint64_t wdt_reg[] = { 0x102b0000, J120_PROBE_WDT_SIZE,
                           0x102b8020, J120_PROBE_WDT_SCRATCH_SIZE };
    uint32_t wdt_irq = J120_PROBE_WDT_IRQ;
    static const uint64_t i2c_reg[J120_PROBE_I2C_COUNT] = {
        0x0a110000, 0x0a111000, 0x0a112000, 0x0a113000,
    };
    static const uint32_t i2c_irq[J120_PROBE_I2C_COUNT] = {
        J120_PROBE_I2C0_IRQ, J120_PROBE_I2C1_IRQ,
        J120_PROBE_I2C2_IRQ, J120_PROBE_I2C3_IRQ,
    };
    uint32_t ipid_mask[J120_PROBE_AIC_EIRS] = { 0 };

    g_assert_nonnull(root);
    g_assert_nonnull(armio);
    g_assert_nonnull(aic);
    g_assert_nonnull(aic_timebase);
    g_assert_nonnull(uart0);
    g_assert_nonnull(wdt);
    for (unsigned int i = 0; i < J120_PROBE_I2C_COUNT; i++) {
        char name[8];

        g_snprintf(name, sizeof(name), "i2c%u", i);
        i2c[i] = apple_dt_node_new(armio, name);
        g_assert_nonnull(i2c[i]);
    }

    apple_dt_set_prop_str(root, "compatible", "J120AP");
    apple_dt_set_prop_str(armio, "compatible", "arm-io,t8011");

    apple_dt_set_prop_str(aic, "compatible", "aic,1");
    apple_dt_set_prop_u32(aic, "AAPL,phandle", 0x1d);
    apple_dt_set_prop(aic, "reg", sizeof(aic_reg), aic_reg);
    apple_dt_set_prop(aic, "ipid-mask", sizeof(ipid_mask), ipid_mask);
    apple_dt_set_prop_u32(aic, "#main-cpus", 1);
    apple_dt_set_prop_u32(aic, "#shared-timestamps", 16);

    apple_dt_set_prop(aic_timebase, "reg", sizeof(aic_timebase_reg),
                      aic_timebase_reg);
    apple_dt_set_prop_str(aic_timebase, "device_type", "timer");

    apple_dt_set_prop_str(uart0, "compatible", "uart-1,samsung");
    apple_dt_set_prop(uart0, "reg", sizeof(uart_reg), uart_reg);
    apple_dt_set_prop_u32(uart0, "interrupts", J120_PROBE_UART0_IRQ);

    apple_dt_set_prop_str(wdt, "compatible", "apple,wdt");
    apple_dt_set_prop(wdt, "reg", sizeof(wdt_reg), wdt_reg);
    apple_dt_set_prop(wdt, "interrupts", sizeof(wdt_irq), &wdt_irq);

    for (unsigned int i = 0; i < J120_PROBE_I2C_COUNT; i++) {
        uint64_t reg[] = { i2c_reg[i], J120_PROBE_I2C_SIZE };

        apple_dt_set_prop_str(i2c[i], "compatible", "i2c,t8011");
        apple_dt_set_prop(i2c[i], "reg", sizeof(reg), reg);
        apple_dt_set_prop_u32(i2c[i], "interrupts", i2c_irq[i]);
    }

    return root;
}

static ARMCPU *j120_probe_create_cpu(MachineState *machine)
{
    Object *cpuobj = object_new(machine->cpu_type);
    ARMCPU *cpu = ARM_CPU(cpuobj);
    MemoryRegion *sysmem = get_system_memory();

    object_property_set_uint(cpuobj, "mp-affinity", 0, &error_fatal);
    if (object_property_find(cpuobj, "cntfrq")) {
        object_property_set_uint(cpuobj, "cntfrq", J120_PROBE_TIMEBASE_HZ,
                                 &error_fatal);
    }
    if (object_property_find(cpuobj, "has_el3")) {
        object_property_set_bool(cpuobj, "has_el3", false, &error_fatal);
    }
    object_property_set_link(cpuobj, "memory", OBJECT(sysmem), &error_fatal);
    object_property_add_child(OBJECT(machine), "cpu", cpuobj);
    qdev_realize(DEVICE(cpuobj), NULL, &error_fatal);
    object_unref(cpuobj);
    return cpu;
}

static void j120_probe_irq_tap(void *opaque, int n, int level)
{
    J120PeripheralProbeState *probe = opaque;

    (void)n;
    probe->irq_level = level != 0;
    probe->irq_events++;
    /* Keep the real CPU endpoint in the path. The CPU is stopped by -S, so
     * this records delivery without executing a guest instruction. */
    qemu_set_irq(probe->cpu_irq, level);
}

static void j120_probe_run_virtual_timers(void)
{
    int64_t before, after;

    /* The virtual clock is normally frozen by -S. Temporarily enabling the
     * host tick source gives the AIC's 64 us timer a bounded, real timestamp
     * without qemu_clock_advance_virtual_time(), whose accelerator hook may be
     * absent in this old QEMU fork. */
    before = qemu_clock_get_ns(QEMU_CLOCK_VIRTUAL);
    cpu_enable_ticks();
    /* -S also disables timer dispatch. Enable it only while the stopped
     * machine's bounded host-time window is sampled; never resume a vCPU. */
    qemu_clock_enable(QEMU_CLOCK_VIRTUAL, true);
    g_usleep(2000);
    for (unsigned int i = 0; i < 4; i++) {
        if (!qemu_clock_run_timers(QEMU_CLOCK_VIRTUAL)) {
            break;
        }
    }
    qemu_clock_enable(QEMU_CLOCK_VIRTUAL, false);
    cpu_disable_ticks();
    after = qemu_clock_get_ns(QEMU_CLOCK_VIRTUAL);
    if (after < before) {
        error_report("j120 peripheral fixture: virtual clock moved backwards");
    }
}

static bool j120_probe_mmio_read32(hwaddr addr, uint32_t *value,
                                   Error **errp)
{
    uint8_t buf[sizeof(uint32_t)] = { 0 };
    MemTxResult result;

    result = address_space_read(&address_space_memory, addr,
                                MEMTXATTRS_UNSPECIFIED, buf, sizeof(buf));
    if (result != MEMTX_OK) {
        if (errp) {
            error_setg(errp, "MMIO read 0x%" HWADDR_PRIx " failed (0x%x)",
                       addr, result);
        }
        return false;
    }
    *value = ldl_le_p(buf);
    return true;
}

static bool j120_probe_mmio_write32(hwaddr addr, uint32_t value,
                                    Error **errp)
{
    uint8_t buf[sizeof(uint32_t)];
    MemTxResult result;

    stl_le_p(buf, value);
    result = address_space_write(&address_space_memory, addr,
                                 MEMTXATTRS_UNSPECIFIED, buf, sizeof(buf));
    if (result != MEMTX_OK) {
        if (errp) {
            error_setg(errp, "MMIO write 0x%" HWADDR_PRIx " failed (0x%x)",
                       addr, result);
        }
        return false;
    }
    return true;
}

static bool j120_probe_mmio_rejected(hwaddr addr, unsigned int width)
{
    uint8_t buf[8] = { 0 };
    MemTxResult result;

    g_assert_cmpuint(width, <=, sizeof(buf));
    result = address_space_read(&address_space_memory, addr,
                                MEMTXATTRS_UNSPECIFIED, buf, width);
    return result != MEMTX_OK;
}

static bool j120_probe_read_pending(unsigned int irq, uint32_t *pending,
                                    Error **errp)
{
    unsigned int bank = irq / 32;

    return j120_probe_mmio_read32(J120_PROBE_AIC_BASE +
                                  J120_AIC_EIR_INT_RO(bank),
                                  pending, errp);
}

static bool j120_probe_route_irq(unsigned int irq, Error **errp)
{
    unsigned int bank = irq / 32;
    uint32_t bit = UINT32_C(1) << (irq & 31);

    if (!j120_probe_mmio_write32(J120_PROBE_AIC_BASE +
                                 J120_AIC_EIR_DEST(irq), 1,
                                 errp)) {
        return false;
    }
    return j120_probe_mmio_write32(J120_PROBE_AIC_BASE +
                                   J120_AIC_EIR_MASK_CLR(bank), bit, errp);
}

static bool j120_probe_route_uart_irq(Error **errp)
{
    return j120_probe_route_irq(J120_PROBE_UART0_IRQ, errp);
}

static bool j120_probe_inject_byte(J120PeripheralProbeState *probe, uint8_t byte,
                                   Error **errp)
{
    int room;

    room = qemu_chr_be_can_write(probe->uart_chardev);
    if (room < 1) {
        if (errp) {
            error_setg(errp, "UART chardev accepted no input (room=%d)", room);
        }
        return false;
    }
    qemu_chr_be_write(probe->uart_chardev, &byte, 1);
    return true;
}

static bool j120_probe_expect_u32(hwaddr addr, uint32_t expected, Error **errp)
{
    uint32_t actual;

    if (!j120_probe_mmio_read32(addr, &actual, errp)) {
        return false;
    }
    if (actual != expected) {
        if (errp) {
            error_setg(errp, "MMIO read 0x%" HWADDR_PRIx ": got 0x%08x, expected 0x%08x",
                       addr, actual, expected);
        }
        return false;
    }
    return true;
}

static bool j120_probe_drain_and_rearm(J120PeripheralProbeState *probe,
                                       uint8_t expected, Error **errp)
{
    uint32_t pending, status, value;

    if (!j120_probe_read_pending(J120_PROBE_UART0_IRQ, &pending, errp)) {
        return false;
    }
    if (!(pending & J120_AIC_VECTOR_BIT)) {
        if (errp && !*errp) {
            error_setg(errp, "AIC raw source did not assert for UART byte");
        }
        return false;
    }
    if (!j120_probe_mmio_read32(J120_PROBE_UART0_BASE + J120_UART_URXH,
                                &value, errp)) {
        return false;
    }
    if (value != expected) {
        if (errp && !*errp) {
            error_setg(errp, "UART RX byte mismatch: got 0x%02x expected 0x%02x",
                       value & 0xff, expected);
        }
        return false;
    }
    if (!j120_probe_mmio_read32(J120_PROBE_UART0_BASE + J120_UART_UTRSTAT,
                                &status, errp)) {
        return false;
    }
    if (status & J120_UART_RX_READY) {
        if (errp && !*errp) {
            error_setg(errp, "UART RX_READY remained asserted after drain");
        }
        return false;
    }
    j120_probe_run_virtual_timers();
    if (!j120_probe_read_pending(J120_PROBE_UART0_IRQ, &pending, errp)) {
        return false;
    }
    if ((pending & J120_AIC_VECTOR_BIT) || probe->irq_level) {
        if (errp && !*errp) {
            error_setg(errp, "AIC/UART IRQ remained asserted after drain");
        }
        return false;
    }
    return j120_probe_mmio_write32(J120_PROBE_AIC_BASE +
                                   J120_AIC_EIR_MASK_CLR(J120_AIC_VECTOR_BANK),
                                   J120_AIC_VECTOR_BIT, errp);
}

static bool j120_probe_wdt_irq_reset(J120PeripheralProbeState *probe,
                                     Error **errp)
{
    hwaddr base = J120_PROBE_WDT_BASE;
    uint32_t pending, control, scratch;
    uint32_t irq_bit = UINT32_C(1) << J120_PROBE_WDT_IRQ;

    /* 24,000 ticks at 24 MHz is 1 ms. The fixture asserts the actual model
     * status and AIC line after dispatch; elapsed host time alone is not proof.
     */
    if (!j120_probe_route_irq(J120_PROBE_WDT_IRQ, errp) ||
        !j120_probe_mmio_write32(base + J120_WDT_CHIP_TIMER, 0, errp) ||
        !j120_probe_mmio_write32(base + J120_WDT_CHIP_INTERRUPT,
                                 J120_WDT_IRQ_THRESHOLD, errp) ||
        !j120_probe_mmio_write32(base + J120_WDT_CHIP_CONTROL,
                                 J120_WDT_CONTROL_IRQ_EN, errp)) {
        return false;
    }

    j120_probe_run_virtual_timers();
    if (!j120_probe_mmio_read32(base + J120_WDT_CHIP_CONTROL,
                                &control, errp)) {
        return false;
    }
    if ((control & (J120_WDT_CONTROL_IRQ_EN | J120_WDT_CONTROL_IRQ_ACK)) !=
        (J120_WDT_CONTROL_IRQ_EN | J120_WDT_CONTROL_IRQ_ACK)) {
        if (errp && !*errp) {
            error_setg(errp, "Apple WDT chip IRQ status did not cross threshold (0x%08x)",
                       control);
        }
        return false;
    }
    if (!probe->irq_level ||
        !j120_probe_read_pending(J120_PROBE_WDT_IRQ, &pending, errp) ||
        !(pending & irq_bit) ||
        !j120_probe_expect_u32(J120_PROBE_AIC_BASE + J120_AIC_IACK,
                               UINT32_C(0x10000) + J120_PROBE_WDT_IRQ, errp)) {
        if (errp && !*errp) {
            error_setg(errp, "Apple WDT IRQ4 did not traverse the AIC");
        }
        return false;
    }

    /* Reset with the watchdog IRQ still active to exercise both device and
     * AIC output deassertion; acknowledging first would hide that lifecycle. */
    if (!j120_probe_mmio_write32(J120_PROBE_WDT_SCRATCH,
                                 J120_WDT_SCRATCH_PATTERN, errp)) {
        return false;
    }
    j120_probe_machine_reset(MACHINE(probe), RESET_TYPE_COLD);
    if (probe->irq_level ||
        !j120_probe_expect_u32(base + J120_WDT_CHIP_CONTROL, 0, errp) ||
        !j120_probe_read_pending(J120_PROBE_WDT_IRQ, &pending, errp) ||
        (pending & irq_bit) ||
        !j120_probe_mmio_read32(J120_PROBE_WDT_SCRATCH, &scratch, errp) ||
        scratch != J120_WDT_SCRATCH_PATTERN) {
        if (errp && !*errp) {
            error_setg(errp, "Apple WDT cold reset state or scratch retention mismatch");
        }
        return false;
    }

    /* Re-arm after reset, then test W1C separately while IRQ is enabled. */
    if (!j120_probe_route_irq(J120_PROBE_WDT_IRQ, errp) ||
        !j120_probe_mmio_write32(base + J120_WDT_CHIP_TIMER, 0, errp) ||
        !j120_probe_mmio_write32(base + J120_WDT_CHIP_INTERRUPT,
                                 J120_WDT_IRQ_THRESHOLD, errp) ||
        !j120_probe_mmio_write32(base + J120_WDT_CHIP_CONTROL,
                                 J120_WDT_CONTROL_IRQ_EN, errp)) {
        return false;
    }
    j120_probe_run_virtual_timers();
    if (!probe->irq_level ||
        !j120_probe_mmio_read32(base + J120_WDT_CHIP_CONTROL,
                                &control, errp) ||
        !(control & J120_WDT_CONTROL_IRQ_ACK) ||
        !j120_probe_read_pending(J120_PROBE_WDT_IRQ, &pending, errp) ||
        !(pending & irq_bit) ||
        !j120_probe_expect_u32(J120_PROBE_AIC_BASE + J120_AIC_IACK,
                               UINT32_C(0x10000) + J120_PROBE_WDT_IRQ, errp)) {
        if (errp && !*errp) {
            error_setg(errp, "Apple WDT did not re-arm after cold reset");
        }
        return false;
    }
    if (!j120_probe_mmio_write32(base + J120_WDT_CHIP_CONTROL,
                                 J120_WDT_CONTROL_IRQ_ACK, errp)) {
        return false;
    }
    j120_probe_run_virtual_timers();
    if (!j120_probe_expect_u32(base + J120_WDT_CHIP_CONTROL, 0, errp) ||
        !j120_probe_read_pending(J120_PROBE_WDT_IRQ, &pending, errp)) {
        return false;
    }
    if (probe->irq_level || (pending & irq_bit)) {
        if (errp && !*errp) {
            error_setg(errp, "Apple WDT IRQ4 reasserted after final W1C (level=%d pending=0x%08x)",
                       probe->irq_level, pending);
        }
        return false;
    }
    return true;
}

static hwaddr j120_probe_i2c_base(unsigned int index)
{
    static const hwaddr base[J120_PROBE_I2C_COUNT] = {
        J120_PROBE_I2C0_BASE, J120_PROBE_I2C1_BASE,
        J120_PROBE_I2C2_BASE, J120_PROBE_I2C3_BASE,
    };

    g_assert_cmpuint(index, <, J120_PROBE_I2C_COUNT);
    return base[index];
}

static unsigned int j120_probe_i2c_irq(unsigned int index)
{
    static const unsigned int irq[J120_PROBE_I2C_COUNT] = {
        J120_PROBE_I2C0_IRQ, J120_PROBE_I2C1_IRQ,
        J120_PROBE_I2C2_IRQ, J120_PROBE_I2C3_IRQ,
    };

    g_assert_cmpuint(index, <, J120_PROBE_I2C_COUNT);
    return irq[index];
}

static bool j120_probe_i2c_assert_irq(J120PeripheralProbeState *probe,
                                      unsigned int irq, Error **errp)
{
    uint32_t pending = 0, vector;
    uint32_t status = 0, mask = 0;
    uint32_t bit = UINT32_C(1) << (irq & 31);
    unsigned int index = irq - J120_PROBE_I2C0_IRQ;
    hwaddr base = j120_probe_i2c_base(index);

    /* Keep failure diagnostics grounded in the controller's observable MMIO
     * state; this does not call a device callback or synthesize an IRQ. */
    j120_probe_mmio_read32(base + J120_I2C_SMSTA, &status, NULL);
    j120_probe_mmio_read32(base + J120_I2C_IMASK, &mask, NULL);

    if (!probe->irq_level ||
        !j120_probe_read_pending(irq, &pending, errp) ||
        !(pending & bit)) {
        if (errp && !*errp) {
            error_setg(errp, "Apple I2C%u IRQ%u did not traverse the AIC (level=%d pending=0x%08x status=0x%08x mask=0x%08x events=%u)",
                       index, irq, probe->irq_level, pending, status, mask,
                       probe->irq_events);
        }
        return false;
    }
    if (!j120_probe_mmio_read32(J120_PROBE_AIC_BASE + J120_AIC_IACK,
                                &vector, errp)) {
        return false;
    }
    if (vector != UINT32_C(0x10000) + irq) {
        if (errp && !*errp) {
            error_setg(errp, "Apple I2C IRQ%u returned AIC vector 0x%08x",
                       irq, vector);
        }
        return false;
    }
    return true;
}

static bool j120_probe_i2c_clear_status(J120PeripheralProbeState *probe,
                                        hwaddr base, unsigned int irq,
                                        Error **errp)
{
    uint32_t pending;
    uint32_t bit = UINT32_C(1) << (irq & 31);

    if (!j120_probe_mmio_write32(base + J120_I2C_SMSTA, UINT32_MAX, errp) ||
        !j120_probe_mmio_read32(base + J120_I2C_SMSTA, &pending, errp)) {
        return false;
    }
    if (pending != 0) {
        if (errp && !*errp) {
            error_setg(errp, "Apple I2C status did not clear (0x%08x)", pending);
        }
        return false;
    }
    if (probe->irq_level ||
        !j120_probe_read_pending(irq, &pending, errp) ||
        (pending & bit)) {
        if (errp && !*errp) {
            error_setg(errp, "Apple I2C IRQ%u remained asserted after status W1C",
                       irq);
        }
        return false;
    }
    /* AIC IACK masks the delivered source until software explicitly unmasks
     * it.  Re-arm the exact source after the controller status is W1C'd so a
     * subsequent transfer observes a fresh level interrupt. */
    return j120_probe_mmio_write32(
        J120_PROBE_AIC_BASE + J120_AIC_EIR_MASK_CLR(irq / 32), bit, errp);
}

static bool j120_probe_i2c_test_controller(J120PeripheralProbeState *probe,
                                           unsigned int index, Error **errp)
{
    const hwaddr base = j120_probe_i2c_base(index);
    const unsigned int irq = j120_probe_i2c_irq(index);
    const uint8_t address = J120_I2C_TEST_ADDRESS + index;
    const uint8_t register_index = 2;
    const uint8_t write_value = 0xa0 + index;
    uint32_t status, value;
    uint32_t mask = J120_I2C_SMSTA_XEN | J120_I2C_SMSTA_NAK |
                    J120_I2C_SMSTA_RX_NOT_EMPTY | J120_I2C_SMSTA_RX_FULL;
    uint32_t bit = UINT32_C(1) << (irq & 31);

#define I2C_CHECK(expr) \
    do { \
        if (!(expr)) { \
            if (errp && !*errp) { \
                error_setg(errp, "Apple I2C%u fixture assertion failed: %s", \
                           index, #expr); \
            } \
            return false; \
        } \
    } while (0)

    I2C_CHECK(j120_probe_route_irq(irq, errp));
    I2C_CHECK(j120_probe_mmio_write32(base + J120_I2C_SMSTA,
                                      UINT32_MAX, errp));
    I2C_CHECK(j120_probe_mmio_write32(base + J120_I2C_IMASK, mask, errp));

    /* Write one register through the real Apple controller. */
    I2C_CHECK(j120_probe_mmio_write32(base + J120_I2C_MTXFIFO,
                                      J120_I2C_MTXFIFO_START |
                                      ((uint32_t)address << 1), errp));
    I2C_CHECK(j120_probe_mmio_write32(base + J120_I2C_MTXFIFO,
                                      register_index, errp));
    I2C_CHECK(j120_probe_mmio_write32(base + J120_I2C_MTXFIFO,
                                      J120_I2C_MTXFIFO_STOP | write_value,
                                      errp));
    /* The Apple AIC samples level sources from its virtual timer. */
    j120_probe_run_virtual_timers();
    I2C_CHECK(j120_probe_mmio_read32(base + J120_I2C_SMSTA, &status, errp));
    I2C_CHECK((status & J120_I2C_SMSTA_XEN) != 0);
    I2C_CHECK((status & J120_I2C_SMSTA_NAK) == 0);
    I2C_CHECK(j120_probe_i2c_assert_irq(probe, irq, errp));
    I2C_CHECK(j120_probe_i2c_clear_status(probe, base, irq, errp));

    /* Repeated-start read exercises the receive FIFO and preserves the
     * selected register across the direction change. */
    I2C_CHECK(j120_probe_mmio_write32(base + J120_I2C_MTXFIFO,
                                      J120_I2C_MTXFIFO_START |
                                      ((uint32_t)address << 1), errp));
    I2C_CHECK(j120_probe_mmio_write32(base + J120_I2C_MTXFIFO,
                                      register_index, errp));
    I2C_CHECK(j120_probe_mmio_write32(base + J120_I2C_MTXFIFO,
                                      J120_I2C_MTXFIFO_START |
                                      ((uint32_t)address << 1) | 1,
                                      errp));
    I2C_CHECK(j120_probe_mmio_write32(base + J120_I2C_MTXFIFO,
                                      J120_I2C_MTXFIFO_READ |
                                      J120_I2C_MTXFIFO_STOP | 1, errp));
    j120_probe_run_virtual_timers();
    I2C_CHECK(j120_probe_mmio_read32(base + J120_I2C_SMSTA, &status, errp));
    I2C_CHECK((status & (J120_I2C_SMSTA_XEN |
                         J120_I2C_SMSTA_RX_NOT_EMPTY)) ==
              (J120_I2C_SMSTA_XEN | J120_I2C_SMSTA_RX_NOT_EMPTY));
    I2C_CHECK(j120_probe_mmio_read32(base + J120_I2C_MRXFIFO, &value, errp));
    I2C_CHECK((value & 0xff) == write_value);
    I2C_CHECK(j120_probe_i2c_assert_irq(probe, irq, errp));
    I2C_CHECK(j120_probe_i2c_clear_status(probe, base, irq, errp));

    /* The slave returns NACK for a data byte.  Stop the transaction after the
     * error, then verify the controller reports both NAK and completion. */
    I2C_CHECK(j120_probe_mmio_write32(base + J120_I2C_MTXFIFO,
                                      J120_I2C_MTXFIFO_START |
                                      ((uint32_t)address << 1), errp));
    I2C_CHECK(j120_probe_mmio_write32(base + J120_I2C_MTXFIFO,
                                      register_index, errp));
    I2C_CHECK(j120_probe_mmio_write32(base + J120_I2C_MTXFIFO,
                                      J120_I2C_TEST_NACK_BYTE, errp));
    j120_probe_run_virtual_timers();
    I2C_CHECK(j120_probe_mmio_read32(base + J120_I2C_SMSTA, &status, errp));
    I2C_CHECK((status & J120_I2C_SMSTA_NAK) != 0);
    I2C_CHECK(j120_probe_mmio_write32(base + J120_I2C_MTXFIFO,
                                      J120_I2C_MTXFIFO_STOP, errp));
    j120_probe_run_virtual_timers();
    I2C_CHECK(j120_probe_mmio_read32(base + J120_I2C_SMSTA, &status, errp));
    I2C_CHECK((status & (J120_I2C_SMSTA_NAK | J120_I2C_SMSTA_XEN)) ==
              (J120_I2C_SMSTA_NAK | J120_I2C_SMSTA_XEN));
    I2C_CHECK(j120_probe_i2c_assert_irq(probe, irq, errp));
    I2C_CHECK(j120_probe_i2c_clear_status(probe, base, irq, errp));
    I2C_CHECK(j120_probe_mmio_write32(base + J120_I2C_IMASK, 0, errp));
    I2C_CHECK(!probe->irq_level);
    I2C_CHECK(j120_probe_read_pending(irq, &status, errp));
    I2C_CHECK((status & bit) == 0);

#undef I2C_CHECK
    return true;
}

static bool j120_probe_i2c_reset_state(J120PeripheralProbeState *probe,
                                       Error **errp)
{
    uint32_t status, mask, count;

    j120_probe_machine_reset(MACHINE(probe), RESET_TYPE_COLD);
    if (probe->irq_level) {
        if (errp) {
            error_setg(errp, "Apple I2C IRQ remained high across cold reset");
        }
        return false;
    }
    for (unsigned int i = 0; i < J120_PROBE_I2C_COUNT; i++) {
        hwaddr base = j120_probe_i2c_base(i);

        if (!j120_probe_mmio_read32(base + J120_I2C_SMSTA, &status, errp) ||
            !j120_probe_mmio_read32(base + J120_I2C_IMASK, &mask, errp) ||
            !j120_probe_mmio_read32(base + J120_I2C_MCNT, &count, errp)) {
            return false;
        }
        if (status != 0 || mask != 0 || count != 0) {
            if (errp && !*errp) {
                error_setg(errp, "Apple I2C%u reset state mismatch: SMSTA=0x%08x IMASK=0x%08x MCNT=0x%08x",
                           i, status, mask, count);
            }
            return false;
        }
    }
    return true;
}

bool j120_probe_run_native_fixture(MachineState *machine, Error **errp)
{
    J120PeripheralProbeState *probe = J120_PERIPHERAL_PROBE(machine);
    uint32_t before, status, time_lo, time_hi;
    uint64_t time_before, time_after;
    Error *local_err = NULL;

    if (autostart || !runstate_check(RUN_STATE_PRELAUNCH) ||
        icount_enabled() || replay_mode != REPLAY_MODE_NONE) {
        error_setg(errp, "J120 peripheral fixture requires -S without icount or replay");
        return false;
    }

    if (probe->fixture_ran) {
        if (!probe->fixture_passed && errp) {
            error_setg(errp, "J120 peripheral fixture already failed");
        }
        return probe->fixture_passed;
    }
    probe->fixture_ran = true;

#define FIXTURE_CHECK(expr) \
    do { \
        if (!(expr)) { \
            if (local_err) { \
                if (errp) { \
                    error_propagate(errp, local_err); \
                } else { \
                    error_free(local_err); \
                } \
                local_err = NULL; \
            } else if (errp) { \
                error_setg(errp, "J120 peripheral fixture assertion failed: %s", #expr); \
            } \
            return false; \
        } \
    } while (0)

    /* AIC1 requires word accesses. The bulk address space API can split
     * unaligned UART accesses into accepted bytes, so use a device that
     * rejects the byte itself as the negative width control. */
    FIXTURE_CHECK(j120_probe_mmio_rejected(J120_PROBE_AIC1_BASE +
                                          APPLE_AIC_TIMEBASE_LO, 1));
    FIXTURE_CHECK(j120_probe_mmio_rejected(J120_PROBE_UART0_BASE +
                                           J120_PROBE_UART0_SIZE, 4));

    FIXTURE_CHECK(j120_probe_mmio_read32(J120_PROBE_AIC1_BASE + APPLE_AIC_TIMEBASE_LO,
                                         &time_lo, &local_err));
    FIXTURE_CHECK(j120_probe_mmio_read32(J120_PROBE_AIC1_BASE + APPLE_AIC_TIMEBASE_HI,
                                         &time_hi, &local_err));
    time_before = ((uint64_t)time_hi << 32) | time_lo;
    j120_probe_run_virtual_timers();
    FIXTURE_CHECK(j120_probe_mmio_read32(J120_PROBE_AIC1_BASE + APPLE_AIC_TIMEBASE_LO,
                                         &time_lo, &local_err));
    FIXTURE_CHECK(j120_probe_mmio_read32(J120_PROBE_AIC1_BASE + APPLE_AIC_TIMEBASE_HI,
                                         &time_hi, &local_err));
    time_after = ((uint64_t)time_hi << 32) | time_lo;
    FIXTURE_CHECK(time_after > time_before);

    FIXTURE_CHECK(j120_probe_mmio_write32(J120_PROBE_UART0_BASE +
                                          J120_UART_UFCON,
                                          J120_UART_FIFO_ENABLE, &local_err));
    FIXTURE_CHECK(j120_probe_route_uart_irq(&local_err));
    FIXTURE_CHECK(j120_probe_inject_byte(probe, 'A', &local_err));
    j120_probe_run_virtual_timers();
    FIXTURE_CHECK(j120_probe_mmio_read32(J120_PROBE_UART0_BASE +
                                         J120_UART_UTRSTAT, &status,
                                         &local_err));
    FIXTURE_CHECK(status & J120_UART_RX_READY);
    FIXTURE_CHECK(probe->irq_events != 0 && probe->irq_level);
    FIXTURE_CHECK(j120_probe_expect_u32(J120_PROBE_AIC_BASE + J120_AIC_IACK,
                                        UINT32_C(0x10000) +
                                        J120_PROBE_UART0_IRQ, &local_err));
    FIXTURE_CHECK(j120_probe_drain_and_rearm(probe, 'A', &local_err));

    FIXTURE_CHECK(j120_probe_inject_byte(probe, 'B', &local_err));
    j120_probe_run_virtual_timers();
    FIXTURE_CHECK(probe->irq_level);
    FIXTURE_CHECK(j120_probe_expect_u32(J120_PROBE_AIC_BASE + J120_AIC_IACK,
                                        UINT32_C(0x10000) +
                                        J120_PROBE_UART0_IRQ, &local_err));
    FIXTURE_CHECK(j120_probe_drain_and_rearm(probe, 'B', &local_err));

    /* A cold reset must lower the CPU output and clear stale source state. */
    FIXTURE_CHECK(j120_probe_inject_byte(probe, 'R', &local_err));
    j120_probe_run_virtual_timers();
    FIXTURE_CHECK(probe->irq_level);
    j120_probe_machine_reset(MACHINE(probe), RESET_TYPE_COLD);
    FIXTURE_CHECK(!probe->irq_level);
    FIXTURE_CHECK(j120_probe_mmio_read32(J120_PROBE_UART0_BASE +
                                         J120_UART_UTRSTAT, &status,
                                         &local_err));
    FIXTURE_CHECK(!(status & J120_UART_RX_READY));
    FIXTURE_CHECK(j120_probe_read_pending(J120_PROBE_UART0_IRQ, &before,
                                          &local_err));
    FIXTURE_CHECK(!(before & J120_AIC_VECTOR_BIT));

    /* Re-arm after reset and prove the non-FIFO path before enabling the
     * smaller hardware FIFO. This catches the single-byte receive semantics
     * separately from FIFO occupancy and then exercises the FIFO path again.
     */
    FIXTURE_CHECK(j120_probe_mmio_write32(J120_PROBE_UART0_BASE +
                                          J120_UART_UFCON, 0, &local_err));
    FIXTURE_CHECK(j120_probe_route_uart_irq(&local_err));
    FIXTURE_CHECK(j120_probe_inject_byte(probe, 'N', &local_err));
    j120_probe_run_virtual_timers();
    FIXTURE_CHECK(j120_probe_mmio_read32(J120_PROBE_UART0_BASE +
                                         J120_UART_UTRSTAT, &status,
                                         &local_err));
    FIXTURE_CHECK(status & J120_UART_RX_READY);
    FIXTURE_CHECK(probe->irq_level);
    FIXTURE_CHECK(j120_probe_expect_u32(J120_PROBE_AIC_BASE + J120_AIC_IACK,
                                        UINT32_C(0x10000) +
                                        J120_PROBE_UART0_IRQ, &local_err));
    FIXTURE_CHECK(j120_probe_drain_and_rearm(probe, 'N', &local_err));

    /* Re-arm with FIFO enabled and prove the post-reset path still works. */
    FIXTURE_CHECK(j120_probe_mmio_write32(J120_PROBE_UART0_BASE +
                                          J120_UART_UFCON,
                                          J120_UART_FIFO_ENABLE, &local_err));
    FIXTURE_CHECK(j120_probe_route_uart_irq(&local_err));
    FIXTURE_CHECK(j120_probe_inject_byte(probe, 'C', &local_err));
    j120_probe_run_virtual_timers();
    FIXTURE_CHECK(probe->irq_level);
    FIXTURE_CHECK(j120_probe_expect_u32(J120_PROBE_AIC_BASE + J120_AIC_IACK,
                                        UINT32_C(0x10000) +
                                        J120_PROBE_UART0_IRQ, &local_err));
    FIXTURE_CHECK(j120_probe_drain_and_rearm(probe, 'C', &local_err));

    FIXTURE_CHECK(j120_probe_wdt_irq_reset(probe, &local_err));

    for (unsigned int i = 0; i < J120_PROBE_I2C_COUNT; i++) {
        FIXTURE_CHECK(j120_probe_i2c_test_controller(probe, i, &local_err));
    }
    FIXTURE_CHECK(j120_probe_i2c_reset_state(probe, &local_err));

    probe->fixture_passed = true;
    return true;

#undef FIXTURE_CHECK
}

static void j120_probe_fixture_bh(void *opaque)
{
    J120PeripheralProbeState *probe = opaque;
    Error *err = NULL;
    bool passed;

    qemu_bh_delete(probe->fixture_bh);
    probe->fixture_bh = NULL;
    passed = j120_probe_native_fixture_test(MACHINE(probe), &err);
    if (passed) {
        info_report("%s", j120_probe_native_fixture_success_marker());
    } else {
        error_report("J120 peripheral fixture: FAIL: %s",
                     err ? error_get_pretty(err) : "unspecified failure");
    }
    error_free(err);
    qemu_system_shutdown_request_with_code(SHUTDOWN_CAUSE_HOST_QMP_QUIT,
                                           passed ? EXIT_SUCCESS : EXIT_FAILURE);
}

static void j120_probe_machine_reset(MachineState *machine, ResetType type)
{
    /* qemu_devices_reset() is intentionally reached through the MachineClass
     * reset hook, which is the QEMU contract for a complete device reset. */
    (void)machine;
    qemu_devices_reset(type);
}

static void j120_probe_init(MachineState *machine)
{
    J120PeripheralProbeState *probe = J120_PERIPHERAL_PROBE(machine);
    MemoryRegion *sysmem = get_system_memory();
    AppleDTNode *armio;
    AppleDTNode *aic_node;
    AppleDTNode *timebase_node;
    AppleDTNode *wdt_node;
    AppleDTNode *i2c_node;
    AppleDTProp *wdt_reg_prop;
    AppleDTProp *wdt_irq_prop;
    uint64_t *wdt_reg;
    uint32_t *wdt_irq;

    if (autostart) {
        error_report("J120 peripheral fixture requires -S");
        exit(EXIT_FAILURE);
    }

    /* The generic CPU is only a bus/IRQ endpoint for this peripheral test. */
    probe->cpu = j120_probe_create_cpu(machine);
    memory_region_add_subregion(sysmem, 0, machine->ram);

    probe->device_tree = j120_probe_make_device_tree();
    armio = apple_dt_get_node(probe->device_tree, "arm-io");
    aic_node = apple_dt_get_node(armio, "aic");
    timebase_node = apple_dt_get_node(armio, "aic-timebase");
    wdt_node = apple_dt_get_node(armio, "wdt");

    probe->aic = apple_aic_create(1, aic_node, timebase_node);
    object_property_add_child(OBJECT(machine), "aic", OBJECT(probe->aic));
    sysbus_realize_and_unref(probe->aic, &error_fatal);
    sysbus_mmio_map(probe->aic, 0, J120_PROBE_AIC_BASE);
    probe->cpu_irq = qdev_get_gpio_in(DEVICE(probe->cpu), ARM_CPU_IRQ);
    probe->aic_tap_irq = qemu_allocate_irq(j120_probe_irq_tap, probe, 0);
    sysbus_connect_irq(probe->aic, 0, probe->aic_tap_irq);

    probe->aic1 = qdev_new(TYPE_APPLE_AIC_TIMEBASE);
    object_property_set_uint(OBJECT(probe->aic1), "clock-hz",
                             J120_PROBE_TIMEBASE_HZ, &error_fatal);
    object_property_add_child(OBJECT(machine), "aic1-timebase",
                              OBJECT(probe->aic1));
    sysbus_realize_and_unref(SYS_BUS_DEVICE(probe->aic1), &error_fatal);
    sysbus_mmio_map(SYS_BUS_DEVICE(probe->aic1), 0, J120_PROBE_AIC1_BASE);

    probe->wdt = apple_wdt_from_node(wdt_node);
    object_property_add_child(OBJECT(machine), "wdt", OBJECT(probe->wdt));
    wdt_reg_prop = apple_dt_get_prop(wdt_node, "reg");
    wdt_irq_prop = apple_dt_get_prop(wdt_node, "interrupts");
    g_assert_nonnull(wdt_reg_prop);
    g_assert_nonnull(wdt_irq_prop);
    wdt_reg = (uint64_t *)wdt_reg_prop->data;
    wdt_irq = (uint32_t *)wdt_irq_prop->data;
    g_assert_cmpuint(wdt_reg_prop->len, ==, 4 * sizeof(uint64_t));
    g_assert_cmpuint(wdt_reg[0], ==, UINT64_C(0x102b0000));
    g_assert_cmpuint(wdt_reg[1], ==, J120_PROBE_WDT_SIZE);
    g_assert_cmpuint(wdt_reg[2], ==, UINT64_C(0x102b8020));
    g_assert_cmpuint(wdt_reg[3], ==, J120_PROBE_WDT_SCRATCH_SIZE);
    g_assert_cmpuint(wdt_irq_prop->len, ==, sizeof(uint32_t));
    g_assert_cmpuint(wdt_irq[0], ==, J120_PROBE_WDT_IRQ);
    sysbus_mmio_map(probe->wdt, 0, J120_PROBE_WDT_BASE);
    sysbus_mmio_map(probe->wdt, 1, J120_PROBE_WDT_SCRATCH);
    sysbus_connect_irq(probe->wdt, 0,
                       qdev_get_gpio_in(DEVICE(probe->aic), wdt_irq[0]));
    sysbus_realize_and_unref(probe->wdt, &error_fatal);

    /* The fixture uses the four J120 DT-derived I2C geometry values: four
     * 0x1000 controller windows at 0x0a110000..0x0a113000 (under arm-io) and
     * IRQs 0xe6..0xe9.  They are mapped through the same arm-io offset as the
     * AIC/UART/WDT above; no controller or slave address is invented here. */
    for (unsigned int i = 0; i < J120_PROBE_I2C_COUNT; i++) {
        char name[8];
        AppleDTProp *reg_prop;
        AppleDTProp *irq_prop;
        uint64_t *reg;
        uint32_t *irq;
        I2CSlave *slave;
        J120I2CTestSlave *test_slave;

        g_snprintf(name, sizeof(name), "i2c%u", i);
        i2c_node = apple_dt_get_node(armio, name);
        g_assert_nonnull(i2c_node);
        reg_prop = apple_dt_get_prop(i2c_node, "reg");
        irq_prop = apple_dt_get_prop(i2c_node, "interrupts");
        g_assert_nonnull(reg_prop);
        g_assert_nonnull(irq_prop);
        g_assert_cmpuint(reg_prop->len, ==, 2 * sizeof(uint64_t));
        g_assert_cmpuint(irq_prop->len, ==, sizeof(uint32_t));
        reg = (uint64_t *)reg_prop->data;
        irq = (uint32_t *)irq_prop->data;
        g_assert_cmpuint(reg[0], ==, UINT64_C(0x0a110000) + i * 0x1000);
        g_assert_cmpuint(reg[1], ==, J120_PROBE_I2C_SIZE);
        g_assert_cmpuint(irq[0], ==, J120_PROBE_I2C0_IRQ + i);

        probe->i2c[i] = apple_i2c_create(name);
        g_assert_nonnull(probe->i2c[i]);
        object_property_add_child(OBJECT(machine), name,
                                  OBJECT(probe->i2c[i]));
        sysbus_mmio_map(probe->i2c[i], 0,
                        UINT64_C(0x200000000) + reg[0]);
        sysbus_connect_irq(probe->i2c[i], 0,
                           qdev_get_gpio_in(DEVICE(probe->aic), irq[0]));
        sysbus_realize_and_unref(probe->i2c[i], &error_fatal);

        probe->i2c_bus[i] = APPLE_I2C(probe->i2c[i])->bus;
        slave = i2c_slave_new(TYPE_J120_I2C_TEST_SLAVE,
                              J120_I2C_TEST_ADDRESS + i);
        test_slave = J120_I2C_TEST_SLAVE(slave);
        test_slave->regs[0] = 0x40 + i;
        test_slave->regs[1] = 0x50 + i;
        test_slave->regs[2] = 0x60 + i;
        test_slave->regs[3] = 0x70 + i;
        if (!i2c_slave_realize_and_unref(slave, probe->i2c_bus[i],
                                         &error_fatal)) {
            error_report("J120 peripheral fixture: failed to realize I2C%u test slave",
                         i);
            exit(EXIT_FAILURE);
        }
    }

    /* A null backend is still a real QOM Chardev. qemu_chr_be_* is used below
     * to inject bytes through the UART frontend, avoiding host file/socket I/O.
     */
    probe->uart_chardev = qemu_chr_new_noreplay(J120_PROBE_NULL_CHARDEV,
                                                "null", false, NULL);
    if (!probe->uart_chardev) {
        error_report("J120 peripheral fixture: failed to create null Chardev");
        exit(1);
    }
    probe->uart0 = apple_uart_create(J120_PROBE_UART0_BASE, 15, 0,
                                     probe->uart_chardev,
                                     qdev_get_gpio_in(DEVICE(probe->aic),
                                                      J120_PROBE_UART0_IRQ));
    /* apple_uart_create() realizes the device and QEMU owns its QOM parent. */

    probe->fixture_bh = qemu_bh_new(j120_probe_fixture_bh, probe);
    qemu_bh_schedule(probe->fixture_bh);
}

static void j120_probe_machine_class_init(ObjectClass *oc, const void *data)
{
    MachineClass *mc = MACHINE_CLASS(oc);

    (void)data;
    mc->desc = "test-only J120 peripheral wiring probe (generic Cortex-A57)";
    mc->init = j120_probe_init;
    mc->reset = j120_probe_machine_reset;
    mc->max_cpus = 1;
    mc->min_cpus = 1;
    mc->default_cpu_type = ARM_CPU_TYPE_NAME("cortex-a57");
    mc->default_ram_size = 64 * MiB;
    mc->default_ram_id = "j120-peripheral-probe.ram";
    mc->no_floppy = true;
    mc->no_cdrom = true;
}

static const TypeInfo j120_probe_machine_typeinfo = {
    .name = TYPE_J120_PERIPHERAL_PROBE,
    .parent = TYPE_MACHINE,
    .instance_size = sizeof(J120PeripheralProbeState),
    .class_init = j120_probe_machine_class_init,
};

static void j120_probe_register_types(void)
{
    type_register_static(&j120_i2c_test_slave_typeinfo);
    type_register_static(&j120_probe_machine_typeinfo);
}

type_init(j120_probe_register_types);

