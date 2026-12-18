/* GPL-2.0-or-later. Extra app ABI; no executable code generation. */
#include "qemu/osdep.h"
#include "qemu-ios-ui.h"
#include <libavcodec/avcodec.h>

#if !defined(CONFIG_TCG_INTERPRETER) && !defined(CONFIG_TCG_THREADED_INTERPRETER)
#error This application requires the interpreter backend
#endif

int onios_interpreter(void) { return 1; }

unsigned onios_codec_mask(void)
{
    return (avcodec_find_decoder(AV_CODEC_ID_AAC) ? 1u : 0u) |
           (avcodec_find_decoder(AV_CODEC_ID_MP3) ? 2u : 0u) |
           (avcodec_find_decoder(AV_CODEC_ID_ALAC) ? 4u : 0u) |
           (avcodec_find_decoder(AV_CODEC_ID_H264) ? 8u : 0u) |
           (avcodec_find_encoder(AV_CODEC_ID_AAC) ? 16u : 0u);
}
