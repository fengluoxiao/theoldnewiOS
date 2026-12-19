/* GPL-2.0-or-later. Bounded, low-frequency observations; no guest writes. */
#include "qemu/osdep.h"
#include "hw/core/cpu.h"
#include "target/arm/cpu.h"
#include "qemu/atomic.h"
#include "qemu/timer.h"
#include "qemu-ios-ui.h"
#include "system/runstate.h"
#include "hw/arm/ipod-agent.h"
#define GUEST_PKG_CORE_ONLY
#include "hw/arm/guest-package.h"
#include <sys/resource.h>
/* The public gles.h also pulls target cpu.h; this atomic-only query is shared. */
int gles_host_context_count(void);
void gles_host_set_allowed(bool);
#include "power-cycle.inc"
void gles_host_prof(uint64_t *call_ns, uint64_t *present_ns);

typedef struct ProgressCPU {
    CPUState *cpu;
    bool pending;                  /* Accessed only with the BQL held. */
    uint64_t samples, last_pc, same_pc;
} ProgressCPU;

static GSList *progress_cpus;
static QEMUTimer *progress_timer;
static unsigned progress_active;
static uint64_t requests, samples, timer_fires, timer_acks, timer_starts;
static int64_t last_loop_us, last_sample_us;

/* The caller holds the device's existing BQL. Counts are observational and
 * deliberately excluded from migration state and guest-visible registers. */
void onios_timer_event(unsigned event)
{
    switch (event) {
    case 1: qatomic_inc(&timer_fires); break;
    case 2: qatomic_inc(&timer_acks); break;
    case 3: qatomic_inc(&timer_starts); break;
    }
}

static void progress_cpu_sample(CPUState *cpu, run_on_cpu_data data)
{
    ProgressCPU *slot = data.host_ptr;
    slot->pending = false;
    if (!qatomic_read(&progress_active)) {
        return;
    }
    CPUClass *cc = CPU_GET_CLASS(cpu);
    uint64_t pc = cc->get_pc ? cc->get_pc(cpu) : 0;
    slot->same_pc = slot->samples && pc == slot->last_pc ? slot->same_pc + 1 : 0;
    slot->last_pc = pc;
    slot->samples++;
    qatomic_inc(&samples);
    qatomic_set(&last_sample_us, g_get_monotonic_time());
    fprintf(stderr, "[FIRMWARE-CPU] sample=%" PRIu64 " cpu=%d pc=0x%016" PRIx64
            " same-pc=%" PRIu64 " halted=%u irq=0x%x exception=%d virtual-ms=%" PRId64 "\n",
            slot->samples, cpu->cpu_index, pc, slot->same_pc, cpu->halted,
            cpu->interrupt_request, cpu->exception_index,
            qemu_clock_get_ms(QEMU_CLOCK_VIRTUAL));
    /* Executed on the vCPU at a work boundary with the BQL held. Never read
     * its registers from UIKit's thread or force single-step execution. */
    if (slot->samples <= 6 || slot->samples % 12 == 0) {
        cpu_dump_state(cpu, stderr, 0);
        ARMCPU *arm_cpu = ARM_CPU(cpu);
        CPUARMState *env = &arm_cpu->env;
        if (!env->aarch64 && (env->uncached_cpsr & CPSR_M) == ARM_CPU_MODE_ABT) {
            fprintf(stderr,
                    "[FIRMWARE-ARM-ABORT] pc=0x%08x lr_abt=0x%08x spsr_abt=0x%08x "
                    "ifsr_ns=0x%08x ifar_ns=0x%08x dfsr_ns=0x%08x dfar_ns=0x%08x "
                    "ifsr_s=0x%08x ifar_s=0x%08x dfsr_s=0x%08x dfar_s=0x%08x "
                    "sctlr_ns=0x%016" PRIx64 " vbar_ns=0x%016" PRIx64
                    " sctlr_s=0x%016" PRIx64 " vbar_s=0x%016" PRIx64
                    " exception-vaddr=0x%016" PRIx64 " exception-fsr=0x%08x\n",
                    (uint32_t)env->regs[15], (uint32_t)env->regs[14], env->spsr,
                    (unsigned)env->cp15.ifsr_ns, (unsigned)env->cp15.ifar_ns,
                    (unsigned)env->cp15.dfsr_ns, (unsigned)env->cp15.dfar_ns,
                    (unsigned)env->cp15.ifsr_s, (unsigned)env->cp15.ifar_s,
                    (unsigned)env->cp15.dfsr_s, (unsigned)env->cp15.dfar_s,
                    (uint64_t)env->cp15.sctlr_ns, (uint64_t)env->cp15.vbar_ns,
                    (uint64_t)env->cp15.sctlr_s, (uint64_t)env->cp15.vbar_s,
                    env->exception.vaddress, env->exception.fsr);
        }
    }
}

static void progress_tick(void *opaque)
{
    qatomic_set(&last_loop_us, g_get_monotonic_time());
    /* Read existing publications only: do not issue guest commands, consume
     * replies, modify its state or mistake an absent agent for a dead CPU. */
    IPodAgent *agent = ipod_agent_acquire();
    g_autofree char *package = guest_pkg_status();
    g_autofree char *escaped = g_strescape(package ? package : "unavailable", NULL);
    fprintf(stderr, "[FIRMWARE-SERVICES] gl-contexts=%d agent=%s package=%.2048s\n",
            gles_host_context_count(),
            agent ? ipod_agent_status(agent, g_get_monotonic_time() / 1000) : "unpublished", escaped);
    if (agent) ipod_agent_free(agent);
    static uint64_t last_gl, last_present;
    uint64_t gl, present;
    gles_host_prof(&gl, &present);
    fprintf(stderr, "[FIRMWARE-PERF] interval-gl-call-ms=%.3f interval-gl-present-ms=%.3f\n",
            (gl-last_gl)/1e6, (present-last_present)/1e6);
    last_gl = gl; last_present = present;
    for (GSList *item = progress_cpus; item; item = item->next) {
        ProgressCPU *slot = item->data;
        /* At most one outstanding request per CPU, even if it is stuck in a
         * host helper. A stalled CPU cannot grow an unbounded work queue. */
        if (!slot->pending) {
            slot->pending = true;
            qatomic_inc(&requests);
            async_run_on_cpu(slot->cpu, progress_cpu_sample, RUN_ON_CPU_HOST_PTR(slot));
        }
    }
    timer_mod(progress_timer, qemu_clock_get_ms(QEMU_CLOCK_REALTIME) + 5000);
}

/* Called once by the engine thread after qemu_init/console attachment. */
void onios_progress_start(void)
{
    CPUState *cpu;
    CPU_FOREACH(cpu) {
        ProgressCPU *slot = g_new0(ProgressCPU, 1);
        slot->cpu = cpu;
        progress_cpus = g_slist_prepend(progress_cpus, slot);
    }
    progress_timer = timer_new_ms(QEMU_CLOCK_REALTIME, progress_tick, NULL);
    qatomic_set(&progress_active, 1);
    fprintf(stderr, "[FIRMWARE-STAGE] main-loop-ready cpus=%u sample-period-ms=5000\n",
            g_slist_length(progress_cpus));
    timer_mod(progress_timer, qemu_clock_get_ms(QEMU_CLOCK_REALTIME) + 250);
}

void onios_progress_stop(void)
{
    qatomic_set(&progress_active, 0);
    timer_del(progress_timer);
    /* Slots outlive any queued CPU work and the heartbeat. One VM per
     * process is enforced by the initialization guard. */
}

/* Safe before engine initialization and if its main loop is unresponsive:
 * only atomic publications are read; no BQL, frame lock or CPU work wait. */
void onios_report_progress(uint64_t presented_serial)
{
    static int64_t origin_us, previous_us, previous_cpu_us;
    int64_t now = g_get_monotonic_time();
    int64_t loop = qatomic_read(&last_loop_us), sampled = qatomic_read(&last_sample_us);
    struct rusage usage;
    int64_t cpu_us = 0;
    double cpu_percent = -1;
    if (!origin_us) {
        origin_us = now;
    }
    if (getrusage(RUSAGE_SELF, &usage) == 0) {
        cpu_us = (int64_t)usage.ru_utime.tv_sec * 1000000 + usage.ru_utime.tv_usec +
                 (int64_t)usage.ru_stime.tv_sec * 1000000 + usage.ru_stime.tv_usec;
        if (previous_us && now > previous_us) {
            cpu_percent = 100.0 * (cpu_us - previous_cpu_us) / (now - previous_us);
        }
    }
    fprintf(stderr, "[HOST-PROGRESS] elapsed-ms=%" PRId64 " ready=%d active=%u"
            " loop-age-ms=%" PRId64 " cpu-sample-age-ms=%" PRId64
            " requested=%" PRIu64 " sampled=%" PRIu64 " process-cpu-pct=%.1f"
            " presented-serial=%" PRIu64 " timer-fire=%" PRIu64
            " timer-ack=%" PRIu64 " timer-start=%" PRIu64 "\n",
            (now - origin_us) / 1000, qemu_ios_ui_ready(), qatomic_read(&progress_active),
            loop ? (now - loop) / 1000 : -1, sampled ? (now - sampled) / 1000 : -1,
            qatomic_read(&requests), qatomic_read(&samples), cpu_percent, presented_serial,
            qatomic_read(&timer_fires), qatomic_read(&timer_acks), qatomic_read(&timer_starts));
    previous_us = now;
    previous_cpu_us = cpu_us;
}
