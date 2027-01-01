#pragma once

#include <stddef.h>
#include <stdint.h>

void ft270_console_write(int32_t fd, const void *data, size_t length);
void ft270_console_text(int32_t fd, const char *text);
void ft270_console_i32(int32_t fd, int32_t value);
void ft270_console_hex(int32_t fd, const uint8_t *data, size_t length);

void ft270_console_puts(const char *text);
void ft270_console_put_i32(int32_t value);
void ft270_console_put_hex(const uint8_t *data, size_t length);
