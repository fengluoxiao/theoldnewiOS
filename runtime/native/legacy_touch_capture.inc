/* This Source Code Form is subject to the Mozilla Public License, v. 2.0. */
/* Included in SDL_uikitview.m. SDL's finger identity is the UITouch address;
 * copy values while that native object is alive, never dereference it later.
 * This is input transport, not a replacement view or event dispatcher. */
typedef struct ONLegacyTouchSample {
    double uptime;
    float radius, radiusTolerance;
    Uint32 taps, kind;
} ONLegacyTouchSample;
SDL_COMPILE_TIME_ASSERT(legacy_touch_sample_size, sizeof(ONLegacyTouchSample) == 24);
SDL_COMPILE_TIME_ASSERT(legacy_touch_sample_taps, offsetof(ONLegacyTouchSample, taps) == 16);
typedef struct ONLegacyTouchNode {
    struct ONLegacyTouchNode *next;
    SDL_FingerID finger;
    Uint32 phase;
    float x, y;
    ONLegacyTouchSample sample;
} ONLegacyTouchNode;
static ONLegacyTouchNode *on_touch_head, *on_touch_tail;
static SDL_bool on_touch_capture;

__attribute__((visibility("default")))
double SDL_iOSLegacyTouchCaptureEnable(int enabled)
{
    /* Both producer and consumer run on SDL/UIKit's main thread. */
    SDL_assert([NSThread isMainThread]);
    while (on_touch_head) {
        ONLegacyTouchNode *node = on_touch_head;
        on_touch_head = node->next;
        SDL_free(node);
    }
    on_touch_tail = NULL;
    on_touch_capture = enabled ? SDL_TRUE : SDL_FALSE;
    return enabled ? [NSProcessInfo processInfo].systemUptime : 0.0;
}

static void ONCaptureLegacyTouch(UITouch *touch, UIView *view, Uint32 phase, CGPoint normalized)
{
    if (!on_touch_capture) return;
    /* Cancellation is queued before SDL's normal finger-up cleanup. */
    if (phase == 3 && touch.phase == UITouchPhaseCancelled) return;
    ONLegacyTouchNode *node = SDL_calloc(1, sizeof(*node));
    if (!node) { SDL_OutOfMemory(); return; }
    node->finger = (SDL_FingerID)(size_t)touch;
    node->phase = phase;
    node->x = normalized.x; node->y = normalized.y;
    node->sample.uptime = touch.timestamp;
    /* SDL's raw normalized coordinates refer to this drawable. Carry radii
     * in drawable pixels; Rust applies its existing viewport/guest mapping. */
    node->sample.radius = touch.majorRadius * view.contentScaleFactor;
    node->sample.radiusTolerance = touch.majorRadiusTolerance * view.contentScaleFactor;
    node->sample.taps = (Uint32)touch.tapCount;
    /* iOS 9 has direct, indirect and Pencil. A modern indirect pointer is
     * still indirect input for that ABI, not a new kind of direct contact. */
    node->sample.kind = touch.type == UITouchTypeIndirectPointer ? 1 : (Uint32)touch.type;
    if (on_touch_tail) on_touch_tail->next = node;
    else on_touch_head = node;
    on_touch_tail = node;
}

__attribute__((visibility("default")))
int SDL_iOSLegacyTouchSampleTake(SDL_FingerID finger, Uint32 phase,
                                float x, float y, ONLegacyTouchSample *sample)
{
    SDL_assert([NSThread isMainThread]);
    if (!sample || !on_touch_capture) return 0;
    ONLegacyTouchNode *previous = NULL, *node = on_touch_head;
    while (node) {
        if (node->finger == finger && node->phase == phase &&
            ((x != x && y != y) ||
             (SDL_fabsf(node->x-x) < 0.0001f && SDL_fabsf(node->y-y) < 0.0001f))) {
            *sample = node->sample;
            if (previous) previous->next = node->next;
            else on_touch_head = node->next;
            if (on_touch_tail == node) on_touch_tail = previous;
            SDL_free(node);
            return 1;
        }
        previous = node;
        node = node->next;
    }
    return 0;
}
