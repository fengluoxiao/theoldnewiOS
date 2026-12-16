/* GPL-2.0-or-later. Relative, unambiguous ZIP names; input excludes trailing NUL. */
#ifndef ONIOS_ZIP_PATH_H
#define ONIOS_ZIP_PATH_H
#include <stdbool.h>
#include <stddef.h>
static inline bool onios_zip_path_valid(const char *name, size_t length)
{
    if (!length || length > 1024 || name[0] == '/') return false;
    size_t begin = 0, depth = 0;
    for (size_t i = 0; i <= length; i++) {
        if (i < length && ((unsigned char)name[i] < 32 || name[i] == '\\' || name[i] == ':')) return false;
        if (i == length || name[i] == '/') {
            size_t n = i - begin;
            if (!n && i == length && begin == length) return true; /* Directory slash. */
            if (!n || (n == 1 && name[begin] == '.') ||
                (n == 2 && name[begin] == '.' && name[begin + 1] == '.') || ++depth > 32) return false;
            begin = i + 1;
        }
    }
    return true;
}
#endif
