#include "HostBatteryWire.h"

#include <assert.h>

static void roundtrip_samples(void) {
    for (int percent = -1; percent <= 100; ++percent) {
        for (unsigned state = 0; state <= 3; ++state) {
            char line[ONFBatteryWireLineCapacity];
            ONFBatteryWireSample sample;
            const size_t length = ONFBatteryWireEncodeSet(line, UINT32_MAX, percent, state);
            assert(length > 0 && ONFBatteryWireParseSet(line, length, &sample));
            assert(sample.sequence == UINT32_MAX && sample.percent == percent && sample.state == state);
            const size_t ack_length = ONFBatteryWireEncodeAck(line, sample.sequence);
            uint32_t acknowledged = 0;
            assert(ack_length > 0 && ONFBatteryWireParseAck(line, ack_length, &acknowledged));
            assert(acknowledged == sample.sequence);
        }
    }
}

static void reject_bad_fields(void) {
    const char *const sets[] = {
        "ONFBAT1 SET 0 50 1\n", "ONFBAT1 SET 4294967296 50 1\n",
        "ONFBAT1 SET 7 -2 1\n", "ONFBAT1 SET 7 101 1\n", "ONFBAT1 SET 7 50 4\n",
        "ONFBAT1 SET +7 50 1\n", "ONFBAT1 SET 7 +50 1\n", "ONFBAT1 SET 7 50 -1\n",
        "ONFBAT1 SET 7 50 1", "ONFBAT1 SET 7 50 1\r\n", "ONFBAT1 SET 7 50 1 \n",
        "ONFBAT1 SET 7  50 1\n", "ONFBAT2 SET 7 50 1\n", "ONFBAT1 ACK 7\n",
        "B 50 1\n", "IDBT 50 1\n", "ONFBAT1 SET 9 1 1\nONFBAT1 SET 7 0 0\n",
    };
    const char embedded_nul[] = "ONFBAT1 SET 7 5\0 1\n";
    ONFBatteryWireSample sample = {123, 45, 3};
    for (size_t index = 0; index < sizeof(sets) / sizeof(sets[0]); ++index)
        assert(!ONFBatteryWireParseSet(sets[index], strlen(sets[index]), &sample));
    assert(!ONFBatteryWireParseSet(embedded_nul, sizeof(embedded_nul) - 1, &sample));
    assert(sample.sequence == 123 && sample.percent == 45 && sample.state == 3);

    const char *const acks[] = {
        "ONFBAT1 ACK 0\n", "ONFBAT1 ACK 4294967296\n", "ONFBAT1 ACK -1\n",
        "ONFBAT1 ACK 1", "ONFBAT1 ACK 1 \n", "ONFBAT1 ACK 1\r\n",
        "ONFBAT2 ACK 1\n", "ONFBAT1 READY\n",
    };
    uint32_t acknowledged = 0;
    for (size_t index = 0; index < sizeof(acks) / sizeof(acks[0]); ++index)
        assert(!ONFBatteryWireParseAck(acks[index], strlen(acks[index]), &acknowledged));
    assert(acknowledged == 0);
    assert(!ONFBatteryWireIsReady(ONFBatteryWireReadyLine, ONFBatteryWireReadyLength - 1));
    assert(ONFBatteryWireIsReady(ONFBatteryWireReadyLine, ONFBatteryWireReadyLength));

    char unused[ONFBatteryWireLineCapacity];
    assert(!ONFBatteryWireEncodeSet(unused, 0, 100, 3));
    assert(!ONFBatteryWireEncodeSet(unused, 1, -2, 3));
    assert(!ONFBatteryWireEncodeSet(unused, 1, 101, 3));
    assert(!ONFBatteryWireEncodeSet(unused, 1, 100, 4));
    assert(!ONFBatteryWireEncodeAck(unused, 0));
}

static void split_and_overlong_lines(void) {
    ONFBatteryWireLine line = {0};
    for (size_t index = 0; index < sizeof(line.bytes); ++index)
        assert(!ONFBatteryWireAppend(&line, 'X'));
    assert(!ONFBatteryWireAppend(&line, '\n'));
    assert(!line.discarding && line.length == 0);
    for (size_t index = 0; index < sizeof(line.bytes) + 9; ++index)
        assert(!ONFBatteryWireAppend(&line, 'X'));
    assert(line.discarding && line.length == 0);
    for (size_t index = 0; index < ONFBatteryWireReadyLength; ++index)
        assert(!ONFBatteryWireAppend(&line, ONFBatteryWireReadyLine[index]));
    assert(!line.discarding && line.length == 0);

    const char *const chunks[] = {"ONFBAT1", " READY\nONFBAT1 ACK 1", "7\nONFBAT1 ACK 23\n"};
    const uint32_t expected[] = {17, 23};
    size_t ready_count = 0, ack_count = 0;
    for (size_t chunk_index = 0; chunk_index < sizeof(chunks) / sizeof(chunks[0]); ++chunk_index) {
        for (const char *cursor = chunks[chunk_index]; *cursor; ++cursor) {
            if (!ONFBatteryWireAppend(&line, *cursor)) continue;
            uint32_t sequence = 0;
            if (ONFBatteryWireIsReady(line.bytes, line.length)) ++ready_count;
            else {
                assert(ack_count < sizeof(expected) / sizeof(expected[0]));
                assert(ONFBatteryWireParseAck(line.bytes, line.length, &sequence));
                assert(sequence == expected[ack_count++]);
            }
            line.length = 0;
        }
    }
    assert(ready_count == 1 && ack_count == 2 && line.length == 0);
}

int main(void) {
    roundtrip_samples();
    reject_bad_fields();
    split_and_overlong_lines();
    return 0;
}
