#pragma once

#include <stdbool.h>
#include <stddef.h>
#include <stdint.h>

enum : size_t {
    FT270_AUDIO_BLOCK_FRAMES = 128,
    FT270_AUDIO_QUEUE_FRAMES = 4096,
};

struct ft270_audio_queue {
    int16_t input[FT270_AUDIO_QUEUE_FRAMES * 2];
    int16_t output[FT270_AUDIO_QUEUE_FRAMES * 2];
    size_t input_frames;
    size_t output_frames;
};

void ft270_audio_queue_reset(struct ft270_audio_queue *queue);
bool ft270_audio_queue_append(
    struct ft270_audio_queue *queue,
    const int16_t *samples,
    size_t frames
);
void ft270_audio_queue_take_block(
    const struct ft270_audio_queue *queue,
    int16_t *block
);
void ft270_audio_queue_consume_input(
    struct ft270_audio_queue *queue,
    size_t frames
);
bool ft270_audio_queue_append_output(
    struct ft270_audio_queue *queue,
    const int16_t *mono,
    size_t frames
);
void ft270_audio_queue_render(
    struct ft270_audio_queue *queue,
    int16_t *destination,
    size_t frames
);
