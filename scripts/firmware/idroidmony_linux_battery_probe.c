#define _POSIX_C_SOURCE 200809L

#include "HostBatteryWire.h"

#include <errno.h>
#include <fcntl.h>
#include <poll.h>
#include <signal.h>
#include <stdlib.h>
#include <sys/mount.h>
#include <sys/stat.h>
#include <time.h>
#include <unistd.h>

static const char Port[] = "/dev/vport0p3";
static const char PortNamePath[] = "/sys/class/virtio-ports/vport0p3/name";
static const char PortName[] = "moe.n4tsu.droidmony.dev\n";
static const char Snapshot[] = "/run/oldnew-host-battery.json";
static volatile sig_atomic_t Stopping;
enum { LeaseMs = 45000, PollMs = 1000, WriteDeadlineMs = 2000 };

static bool mount_probe_filesystems(void) {
    return mount("devtmpfs", "/dev", "devtmpfs", MS_NOSUID, NULL) == 0 &&
           mount("sysfs", "/sys", "sysfs", MS_RDONLY | MS_NOSUID | MS_NODEV | MS_NOEXEC, NULL) == 0 &&
           mount("tmpfs", "/run", "tmpfs", MS_NOSUID | MS_NODEV | MS_NOEXEC,
                 "mode=0755,size=1m") == 0;
}

static void stop_probe(int signal_number) {
    (void)signal_number;
    Stopping = 1;
}

static int64_t monotonic_ms(void) {
    struct timespec now;
    if (clock_gettime(CLOCK_MONOTONIC, &now) != 0) return -1;
    return (int64_t)now.tv_sec * 1000 + now.tv_nsec / 1000000;
}

static int open_battery_port(void) {
    int name_file = open(PortNamePath, O_RDONLY | O_CLOEXEC);
    if (name_file < 0) return -1;
    char name[sizeof(PortName)];
    ssize_t size = read(name_file, name, sizeof(name));
    close(name_file);
    if (size != (ssize_t)sizeof(PortName) - 1 || memcmp(name, PortName, (size_t)size) != 0)
        return -1;
    int descriptor = open(Port, O_RDWR | O_NONBLOCK | O_NOCTTY | O_CLOEXEC | O_NOFOLLOW);
    if (descriptor < 0) return -1;
    struct stat attributes;
    if (fstat(descriptor, &attributes) == 0 && S_ISCHR(attributes.st_mode)) return descriptor;
    close(descriptor);
    return -1;
}

static bool write_frame(int descriptor, const char *bytes, size_t length) {
    int64_t now = monotonic_ms();
    if (now < 0) return false;
    const int64_t deadline = now + WriteDeadlineMs;
    while (length && !Stopping) {
        now = monotonic_ms();
        if (now < 0 || now >= deadline) return false;
        struct pollfd event = {descriptor, POLLOUT, 0};
        const int ready = poll(&event, 1, (int)(deadline - now));
        if (ready < 0 && errno == EINTR) continue;
        if (ready <= 0 || event.revents & (POLLERR | POLLHUP | POLLNVAL) ||
            !(event.revents & POLLOUT)) return false;
        const ssize_t sent = write(descriptor, bytes, length);
        if (sent < 0 && (errno == EINTR || errno == EAGAIN)) continue;
        if (sent <= 0) return false;
        bytes += sent;
        length -= (size_t)sent;
    }
    return length == 0;
}

static bool discard_pending_input(int descriptor) {
    char bytes[256];
    for (unsigned attempt = 0; attempt < 256 && !Stopping; ++attempt) {
        const ssize_t received = read(descriptor, bytes, sizeof(bytes));
        if (received < 0 && errno == EAGAIN) return true;
        if (received < 0 && errno == EINTR) continue;
        if (received <= 0) break;
    }
    return false;
}

static bool publish_sample(ONFBatteryWireSample sample, int64_t observed_ms) {
    static const char *const states[] = {"unknown", "unplugged", "charging", "full"};
    char file[] = "/run/.oldnew-host-battery.XXXXXX";
    int descriptor = mkstemp(file);
    if (descriptor < 0) return false;
    char level[5] = "null";
    if (sample.percent >= 0) snprintf(level, sizeof(level), "%d", sample.percent);
    bool written = dprintf(descriptor,
        "{\"schema\":1,\"sequence\":%" PRIu32 ",\"level_percent\":%s,"
        "\"charge_state\":\"%s\",\"observed_monotonic_ms\":%" PRId64
        ",\"lease_ms\":%d}\n", sample.sequence, level, states[sample.state],
        observed_ms, LeaseMs) > 0;
    if (written) written = fchmod(descriptor, 0644) == 0;
    if (close(descriptor) != 0) written = false;
    if (written && rename(file, Snapshot) == 0) return true;
    unlink(file);
    return false;
}

static void receive_snapshots(int descriptor) {
    if (!discard_pending_input(descriptor) ||
        !write_frame(descriptor, ONFBatteryWireReadyLine, ONFBatteryWireReadyLength)) return;
    ONFBatteryWireLine line = {0};
    int64_t valid_until = 0;
    while (!Stopping) {
        struct pollfd event = {descriptor, POLLIN, 0};
        const int ready = poll(&event, 1, PollMs);
        if (ready < 0 && errno != EINTR) return;
        if (ready > 0 && event.revents & (POLLERR | POLLHUP | POLLNVAL)) return;
        const int64_t now = monotonic_ms();
        if (now < 0) return;
        if (valid_until && now >= valid_until) {
            unlink(Snapshot);
            valid_until = 0;
        }
        if (ready <= 0 || !(event.revents & POLLIN)) continue;
        char bytes[256];
        const ssize_t received = read(descriptor, bytes, sizeof(bytes));
        if (received < 0 && (errno == EINTR || errno == EAGAIN)) continue;
        if (received <= 0) return;
        for (ssize_t index = 0; index < received; ++index) {
            if (!ONFBatteryWireAppend(&line, bytes[index])) continue;
            ONFBatteryWireSample sample;
            const bool valid = ONFBatteryWireParseSet(line.bytes, line.length, &sample);
            line.length = 0;
            if (!valid) continue;
            if (!publish_sample(sample, now)) return;
            valid_until = now + LeaseMs;
            char ack[ONFBatteryWireLineCapacity];
            const size_t ack_length = ONFBatteryWireEncodeAck(ack, sample.sequence);
            if (!ack_length || !write_frame(descriptor, ack, ack_length)) return;
        }
    }
}

int main(void) {
    if (getpid() == 1 && !mount_probe_filesystems()) {
        perror("battery fixture mounts");
        return 1;
    }
    struct sigaction action = {.sa_handler = stop_probe};
    sigemptyset(&action.sa_mask);
    if (sigaction(SIGINT, &action, NULL) != 0 || sigaction(SIGTERM, &action, NULL) != 0)
        return 1;
    unlink(Snapshot);
    while (!Stopping) {
        const int descriptor = open_battery_port();
        if (descriptor >= 0) {
            receive_snapshots(descriptor);
            close(descriptor);
            unlink(Snapshot);
        }
        if (!Stopping) {
            const struct timespec pause = {1, 0};
            nanosleep(&pause, NULL);
        }
    }
    return 0;
}
