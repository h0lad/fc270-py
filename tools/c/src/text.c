#include "ft270/text.h"

size_t ft270_text_length(const char *text) {
    size_t length = 0;
    while (text[length] != '\0') {
        ++length;
    }
    return length;
}

bool ft270_text_equal(const char *left, const char *right) {
    while (*left != '\0' && *left == *right) {
        ++left;
        ++right;
    }
    return *left == *right;
}

bool ft270_text_starts_with(const char *text, const char *prefix) {
    while (*prefix != '\0') {
        if (*text++ != *prefix++) {
            return false;
        }
    }
    return true;
}

bool ft270_text_contains(const char *text, const char *needle) {
    size_t needle_length = ft270_text_length(needle);
    if (needle_length == 0) {
        return true;
    }
    for (size_t index = 0; text[index] != '\0'; ++index) {
        size_t matched = 0;
        while (matched < needle_length && text[index + matched] == needle[matched]) {
            ++matched;
        }
        if (matched == needle_length) {
            return true;
        }
    }
    return false;
}

int32_t ft270_parse_i32(const char *text) {
    bool negative = false;
    int32_t value = 0;

    if (*text == '-') {
        negative = true;
        ++text;
    }
    while (*text >= '0' && *text <= '9') {
        value = value * 10 + (*text - '0');
        ++text;
    }
    return negative ? -value : value;
}

int8_t ft270_hex_nibble(char value) {
    if (value >= '0' && value <= '9') {
        return (int8_t)(value - '0');
    }
    if (value >= 'a' && value <= 'f') {
        return (int8_t)(value - 'a' + 10);
    }
    if (value >= 'A' && value <= 'F') {
        return (int8_t)(value - 'A' + 10);
    }
    return -1;
}

size_t ft270_parse_hex(const char *text, uint8_t *output, size_t capacity) {
    size_t count = 0;

    while (*text != '\0' && count < capacity) {
        int8_t high = ft270_hex_nibble(*text++);
        if (high < 0) {
            break;
        }
        int8_t low = ft270_hex_nibble(*text++);
        if (low < 0) {
            break;
        }
        output[count++] = (uint8_t)(((uint8_t)high << 4u) | (uint8_t)low);
    }
    return count;
}

uint16_t ft270_swap16(uint16_t value) {
    return (uint16_t)((value >> 8u) | (value << 8u));
}
