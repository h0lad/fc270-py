#pragma once

#include <stdbool.h>
#include <stddef.h>
#include <stdint.h>

size_t ft270_text_length(const char *text);
bool ft270_text_equal(const char *left, const char *right);
bool ft270_text_starts_with(const char *text, const char *prefix);
bool ft270_text_contains(const char *text, const char *needle);
int32_t ft270_parse_i32(const char *text);
int8_t ft270_hex_nibble(char value);
size_t ft270_parse_hex(const char *text, uint8_t *output, size_t capacity);
uint16_t ft270_swap16(uint16_t value);
