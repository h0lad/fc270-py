#pragma once

#include <stddef.h>
#include <stdint.h>

struct ft270_runtime_stats {
    uint32_t frame_calls;
    uint32_t bf_calls;
    uint32_t ssl_calls;
    size_t output_frames;
};

void ft270_runtime_record_frame(void);
void ft270_runtime_process(int16_t *buffer, size_t bytes);
void ft270_runtime_get_stats(struct ft270_runtime_stats *stats);
