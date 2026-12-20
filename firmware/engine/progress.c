/* GPL-2.0-or-later. Bounded, low-frequency observations; no guest writes. */
#include "qemu/osdep.h"
#include "hw/core/cpu.h"
#include "qemu/atomic.h"
#include "qemu/timer.h"
#include "qemu-ios-ui.h"
#include "system/tcg.h"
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
void onios_arm_abort_snapshot(CPUState *cpu);
#ifdef CONFIG_TCG_THREADED_INTERPRETER
extern uint64_t onios_guest_tb_count;
extern uint64_t onios_guest_tb_pc;
extern uint64_t onios_guest_tb_icount;
extern uint64_t onios_guest_tb_active;
extern uint64_t onios_guest_tb_exec_start_us;
extern uint64_t onios_guest_tb_exec_stream;
extern uint64_t onios_cpu_tb_active;
extern uint64_t onios_cpu_tb_stage;
extern uint64_t onios_cpu_tb_start_us;
#else
static uint64_t onios_guest_tb_count, onios_guest_tb_pc, onios_guest_tb_icount;
static uint64_t onios_guest_tb_active, onios_guest_tb_exec_start_us, onios_guest_tb_exec_stream;
static uint64_t onios_cpu_tb_active, onios_cpu_tb_stage, onios_cpu_tb_start_us;
#endif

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
static int progress_mttcg = -1;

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
        onios_arm_abort_snapshot(cpu);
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
    static QemuIosStorageStats last_storage;
    QemuIosStorageStats storage;
    qemu_ios_storage_stats(&storage);
    fprintf(stderr, "[FIRMWARE-NAND] page-reads=%" PRIu64 " page-read-bytes=%" PRIu64
            " page-read-ms=%.3f page-writes=%" PRIu64 " page-write-bytes=%" PRIu64
            " page-write-ms=%.3f page-erases=%" PRIu64 " page-erase-ms=%.3f"
            " raw-direct-ops=%" PRIu64 " raw-direct-bytes=%" PRIu64
            " raw-direct-ms=%.3f raw-block-ops=%" PRIu64 " raw-block-bytes=%" PRIu64
            " raw-block-ms=%.3f\n",
            storage.read_ops - last_storage.read_ops,
            storage.read_bytes - last_storage.read_bytes,
            (storage.read_ns - last_storage.read_ns) / 1e6,
            storage.write_ops - last_storage.write_ops,
            storage.write_bytes - last_storage.write_bytes,
            (storage.write_ns - last_storage.write_ns) / 1e6,
            storage.erase_ops - last_storage.erase_ops,
            (storage.erase_ns - last_storage.erase_ns) / 1e6,
            storage.raw_direct_ops - last_storage.raw_direct_ops,
            storage.raw_direct_bytes - last_storage.raw_direct_bytes,
            (storage.raw_direct_ns - last_storage.raw_direct_ns) / 1e6,
            storage.raw_block_ops - last_storage.raw_block_ops,
            storage.raw_block_bytes - last_storage.raw_block_bytes,
            (storage.raw_block_ns - last_storage.raw_block_ns) / 1e6);
    last_storage = storage;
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
    qatomic_set(&progress_mttcg, qemu_tcg_mttcg_enabled());
    fprintf(stderr, "[FIRMWARE-ACCEL] mttcg=%d vcpus=%u%c",
            qatomic_read(&progress_mttcg), (unsigned)g_slist_length(progress_cpus), 10);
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
    fprintf(stderr, "[HOST-ACCEL] mttcg=%d vcpus=%u guest-tbs=%" PRIu64
            " last-tb-pc=0x%08" PRIx64 " last-tb-insns=%" PRIu64
            " tb-active=%" PRIu64 " tb-age-ms=%" PRId64 " tb-stream=0x%" PRIx64 "%c",
            qatomic_read(&progress_mttcg), (unsigned)g_slist_length(progress_cpus),
            qatomic_read(&onios_guest_tb_count), qatomic_read(&onios_guest_tb_pc),
            qatomic_read(&onios_guest_tb_icount), qatomic_read(&onios_guest_tb_active),
            qatomic_read(&onios_guest_tb_active) ?
                (g_get_monotonic_time() - qatomic_read(&onios_guest_tb_exec_start_us)) / 1000 : 0,
            qatomic_read(&onios_guest_tb_exec_stream), 10);
    fprintf(stderr, "[HOST-TB-DISPATCH] active=%" PRIu64 " stage=%" PRIu64
            " age-ms=%" PRId64 "%c",
            qatomic_read(&onios_cpu_tb_active), qatomic_read(&onios_cpu_tb_stage),
            qatomic_read(&onios_cpu_tb_active) ?
                (g_get_monotonic_time() - qatomic_read(&onios_cpu_tb_start_us)) / 1000 : 0,
            10);
    previous_us = now;
    previous_cpu_us = cpu_us;
}
