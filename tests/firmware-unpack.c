/* Offline pixel-data contract. Does not test an iOS app or a GPU. */
#include "../firmware/engine/unpack.h"
#include <assert.h>
int main(void)
{
    const uint8_t padded[] = {1,2,3,4,5,6,90,91,7,8,9,10,11,12};
    const uint8_t expected[] = {1,2,3,4,5,6,7,8,9,10,11,12};
    uint8_t output[14];
    memset(output, 0xcc, sizeof(output));
    assert(onios_tighten_rows(padded, sizeof(padded), output+1, 12, 2, 2, 3, 8));
    assert(!memcmp(output+1, expected, 12));
    assert(output[0] == 0xcc && output[13] == 0xcc);
    assert(!onios_tighten_rows(padded, 13, output+1, 12, 2, 2, 3, 8));
    assert(!onios_tighten_rows(padded, 14, output+1, 11, 2, 2, 3, 8));
    assert(!onios_tighten_rows(padded, 14, output+1, 12, 2, 2, 3, 5));
    assert(!onios_tighten_rows(padded, 14, output+1, 12, SIZE_MAX, 2, 3, 8));
    assert(!onios_tighten_rows(padded, 14, output+1, 12, 2, SIZE_MAX, 3, 8));
    return 0;
}
