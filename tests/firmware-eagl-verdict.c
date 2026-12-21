/* Exercise exact production self-test control flow with deterministic leaves.
 * This does not execute OpenGLES, UIKit, iOS or guest code. */
#include <stdbool.h>
#include <stdio.h>
#include <string.h>
static unsigned core_mask, mapped_mask;
static unsigned core_calls[3], surface_calls[3], order;
static bool native_test(unsigned api)
{
    if (api < 1 || api > 2) return false;
    core_calls[api]++;
    order = order * 10 + api;
    return (core_mask & (1u << (api - 1))) != 0;
}
static bool native_surface_test(unsigned api)
{
    if (api < 1 || api > 2) return false;
    surface_calls[api]++;
    order = order * 10 + api + 2;
    return (mapped_mask & (1u << (api - 1))) != 0;
}
#ifndef ONIOS_EAGL_VERDICT_FUNCTION
#error Define ONIOS_EAGL_VERDICT_FUNCTION as the extracted production function include
#endif
#include ONIOS_EAGL_VERDICT_FUNCTION
int main(void)
{
    unsigned tested = 0;
    for (core_mask = 0; core_mask < 4; core_mask++) {
        for (mapped_mask = 0; mapped_mask < 4; mapped_mask++) {
            memset(core_calls, 0, sizeof(core_calls));
            memset(surface_calls, 0, sizeof(surface_calls));
            order = 0;
            int actual = onios_eagl_selftest();
            bool success = core_mask == 3;
            if ((actual == 0) != success ||
                core_calls[1] != 1 || core_calls[2] != 1 ||
                surface_calls[1] != 1 || surface_calls[2] != 1 ||
                order != 1234) {
                fprintf(stderr, "FAIL core-mask=%u mapped-mask=%u return=%d "
                    "core-calls=%u,%u surface-calls=%u,%u order=%u\n",
                    core_mask, mapped_mask, actual, core_calls[1], core_calls[2],
                    surface_calls[1], surface_calls[2], order);
                return 1;
            }
            tested++;
        }
    }
    printf("PASS production EAGL verdict control flow: %u cases; no GPU/iOS/guest executed\n", tested);
    return tested == 16 ? 0 : 2;
}
