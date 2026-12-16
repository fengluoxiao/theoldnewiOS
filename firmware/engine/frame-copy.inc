/* GPL-2.0-or-later. Included at the end of the pinned qemu-ios-ui.c.
 * The frame ring's own lock protects the entire copy against wraparound. */
bool onios_frame_changed(uint64_t serial)
{
    ios_init_frame_lock();
    qemu_mutex_lock(&ios.frame_lock);
    bool changed = ios.published >= 0 && ios.serial != serial;
    qemu_mutex_unlock(&ios.frame_lock);
    return changed;
}

bool onios_copy_frame(void *destination, size_t capacity, int *width,
                      int *height, uint64_t *serial)
{
    bool copied = false;
    ios_init_frame_lock();
    qemu_mutex_lock(&ios.frame_lock);
    if (ios.published >= 0 && ios.serial != *serial && ios.width > 0 &&
        ios.height > 0 && (size_t)ios.width <= SIZE_MAX / 4 / (size_t)ios.height) {
        size_t size = (size_t)ios.width * (size_t)ios.height * 4;
        if (size <= capacity) {
            memcpy(destination, ios.buf[ios.published], size);
            *width = ios.width;
            *height = ios.height;
            *serial = ios.serial;
            copied = true;
        }
    }
    qemu_mutex_unlock(&ios.frame_lock);
    return copied;
}
