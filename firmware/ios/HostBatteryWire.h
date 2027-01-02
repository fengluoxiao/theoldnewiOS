#ifndef ONF_HOST_BATTERY_WIRE_H
#define ONF_HOST_BATTERY_WIRE_H

#include <inttypes.h>
#include <stdbool.h>
#include <stddef.h>
#include <stdint.h>
#include <stdio.h>
#include <string.h>

enum { ONFBatteryWireLineCapacity = 64 };

typedef struct {
    uint32_t sequence;
    int percent;
    unsigned state;
} ONFBatteryWireSample;

typedef struct {
    char bytes[ONFBatteryWireLineCapacity];
    size_t length;
    bool discarding;
} ONFBatteryWireLine;

/* Wire-compatible with iDroid's kernel/hostlink.h battery::Report. */
typedef struct {
    int32_t percent;
    int32_t status;
    int32_t plugged;
    int32_t present;
    int32_t temperature;
    int32_t voltage;
    int32_t current;
    int32_t charge;
    int32_t cycles;
} ONFHostBatteryReport;

enum {
    ONFHostBatteryStatusUnknown = 1,
    ONFHostBatteryStatusCharging = 2,
    ONFHostBatteryStatusDischarging = 3,
    ONFHostBatteryStatusNotCharging = 4,
    ONFHostBatteryStatusFull = 5,
    ONFHostBatteryPresent = 1,
    ONFHostBatteryNotPresent = 0,
    ONFHostBatteryUnknownValue = -1,
    ONFHostBatteryWireRecordSize = 4 + sizeof(ONFHostBatteryReport),
};

static const uint32_t ONFHostBatteryMagic = UINT32_C(0x54424449); /* IDBT */

static inline void ONFHostBatteryPutLE32(uint8_t *output, uint32_t value) {
    output[0] = (uint8_t)value;
    output[1] = (uint8_t)(value >> 8);
    output[2] = (uint8_t)(value >> 16);
    output[3] = (uint8_t)(value >> 24);
}

static inline void ONFHostBatteryReportEncode(
        uint8_t output[ONFHostBatteryWireRecordSize],
        const ONFHostBatteryReport *report) {
    ONFHostBatteryPutLE32(output, ONFHostBatteryMagic);
    const int32_t values[9] = {
        report->percent, report->status, report->plugged, report->present,
        report->temperature, report->voltage, report->current,
        report->charge, report->cycles,
    };
    for (size_t index = 0; index < 9; ++index)
        ONFHostBatteryPutLE32(output + 4 + index * 4, (uint32_t)values[index]);
}

static const char ONFBatteryWireReadyLine[] = "ONFBAT1 READY\n";
enum { ONFBatteryWireReadyLength = sizeof(ONFBatteryWireReadyLine) - 1 };

static inline bool ONFBatteryWireIsReady(const char *line, size_t length) {
    return length == ONFBatteryWireReadyLength &&
           memcmp(line, ONFBatteryWireReadyLine, length) == 0;
}

static inline size_t ONFBatteryWireEncodeSet(char output[ONFBatteryWireLineCapacity],
                                             uint32_t sequence, int percent, unsigned state) {
    if (!sequence || percent < -1 || percent > 100 || state > 3) return 0;
    int length = snprintf(output, ONFBatteryWireLineCapacity,
        "ONFBAT1 SET %" PRIu32 " %d %u\n", sequence, percent, state);
    return length > 0 && length < ONFBatteryWireLineCapacity ? (size_t)length : 0;
}

static inline size_t ONFBatteryWireEncodeAck(char output[ONFBatteryWireLineCapacity],
                                             uint32_t sequence) {
    if (!sequence) return 0;
    int length = snprintf(output, ONFBatteryWireLineCapacity,
        "ONFBAT1 ACK %" PRIu32 "\n", sequence);
    return length > 0 && length < ONFBatteryWireLineCapacity ? (size_t)length : 0;
}

static inline bool ONFBatteryWireAppend(ONFBatteryWireLine *line, char byte) {
    if (line->discarding || line->length == sizeof(line->bytes)) {
        line->length = 0;
        line->discarding = byte != '\n';
        return false;
    }
    line->bytes[line->length++] = byte;
    return byte == '\n';
}

static inline bool ONFBatteryWireReadDecimal(const char **cursor, const char *end,
                                             uint32_t limit, uint32_t *value) {
    if (*cursor == end || **cursor < '0' || **cursor > '9') return false;
    uint32_t parsed = 0;
    do {
        uint32_t digit = (uint32_t)(**cursor - '0');
        if (parsed > limit / 10 || (parsed == limit / 10 && digit > limit % 10))
            return false;
        parsed = parsed * 10 + digit;
        ++*cursor;
    } while (*cursor != end && **cursor >= '0' && **cursor <= '9');
    *value = parsed;
    return true;
}

static inline bool ONFBatteryWireParseAck(const char *line, size_t length,
                                          uint32_t *sequence) {
    static const char prefix[] = "ONFBAT1 ACK ";
    const size_t prefixLength = sizeof(prefix) - 1;
    if (length <= prefixLength || length > ONFBatteryWireLineCapacity ||
        line[length - 1] != '\n' || memcmp(line, prefix, prefixLength) != 0)
        return false;
    const char *cursor = line + prefixLength;
    const char *end = line + length - 1;
    uint32_t parsed;
    if (!ONFBatteryWireReadDecimal(&cursor, end, UINT32_MAX, &parsed) ||
        cursor != end || !parsed) return false;
    *sequence = parsed;
    return true;
}

static inline bool ONFBatteryWireParseSet(const char *line, size_t length,
                                          ONFBatteryWireSample *sample) {
    static const char prefix[] = "ONFBAT1 SET ";
    const size_t prefixLength = sizeof(prefix) - 1;
    if (length <= prefixLength || length > ONFBatteryWireLineCapacity ||
        line[length - 1] != '\n' || memcmp(line, prefix, prefixLength) != 0)
        return false;
    const char *cursor = line + prefixLength;
    const char *end = line + length - 1;
    uint32_t sequence, percent = 0, state;
    if (!ONFBatteryWireReadDecimal(&cursor, end, UINT32_MAX, &sequence) ||
        !sequence || cursor == end || *cursor++ != ' ') return false;
    const bool unknown = end - cursor >= 2 && cursor[0] == '-' && cursor[1] == '1';
    if (unknown) cursor += 2;
    else if (!ONFBatteryWireReadDecimal(&cursor, end, 100, &percent)) return false;
    if (cursor == end || *cursor++ != ' ' ||
        !ONFBatteryWireReadDecimal(&cursor, end, 3, &state) || cursor != end) return false;
    sample->sequence = sequence;
    sample->percent = unknown ? -1 : (int)percent;
    sample->state = state;
    return true;
}

#endif
