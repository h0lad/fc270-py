#pragma once

#include <stddef.h>
#include <stdint.h>

struct ft270_mi_ai_frame {
    uint8_t reserved[8];
    int16_t *pcm;
    uint8_t gap[0x54 - 12];
    uint32_t byte_length;
} __attribute__((packed));

static_assert(offsetof(struct ft270_mi_ai_frame, pcm) == 0x08);
static_assert(offsetof(struct ft270_mi_ai_frame, byte_length) == 0x54);

int MI_AI_GetFrame(int device, unsigned int channel, void *frame, void *extra, int timeout);
