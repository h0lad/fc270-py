#include "ft270/console.h"

#include "ft270/syscall.h"
#include "ft270/text.h"

void ft270_console_write(int32_t fd, const void *data, size_t length) {
    const uint8_t *cursor = data;
    size_t remaining = length;

    while (remaining > 0) {
        long written = ft270_sys_write(fd, cursor, remaining);
        if (written <= 0) {
            return;
        }
        cursor += (size_t)written;
        remaining -= (size_t)written;
    }
}

void ft270_console_text(int32_t fd, const char *text) {
    ft270_console_write(fd, text, ft270_text_length(text));
}

void ft270_console_i32(int32_t fd, int32_t value) {
    char buffer[16];
    size_t index = 0;
    uint32_t magnitude = value < 0 ? 0u - (uint32_t)value : (uint32_t)value;

    if (value < 0) {
        ft270_console_write(fd, "-", 1);
    }
    if (magnitude == 0) {
        ft270_console_write(fd, "0", 1);
        return;
    }
    while (magnitude > 0) {
        uint32_t quotient = 0;
        uint32_t remainder = magnitude;
        while (remainder >= 10u) {
            remainder -= 10u;
            ++quotient;
        }
        buffer[index++] = (char)('0' + remainder);
        magnitude = quotient;
    }
    while (index > 0) {
        --index;
        ft270_console_write(fd, &buffer[index], 1);
    }
}

void ft270_console_hex(int32_t fd, const uint8_t *data, size_t length) {
    static const char digits[] = "0123456789abcdef";
    char pair[2];

    for (size_t index = 0; index < length; ++index) {
        pair[0] = digits[data[index] >> 4u];
        pair[1] = digits[data[index] & 0x0fu];
        ft270_console_write(fd, pair, sizeof(pair));
    }
}

void ft270_console_puts(const char *text) {
    ft270_console_text(1, text);
}

void ft270_console_put_i32(int32_t value) {
    ft270_console_i32(1, value);
}

void ft270_console_put_hex(const uint8_t *data, size_t length) {
    ft270_console_hex(1, data, length);
}
