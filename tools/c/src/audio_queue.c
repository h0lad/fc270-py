#include "ft270/audio_queue.h"

void ft270_audio_queue_reset(struct ft270_audio_queue *queue) {
    queue->input_frames = 0;
    queue->output_frames = 0;
}

bool ft270_audio_queue_append(
    struct ft270_audio_queue *queue,
    const int16_t *samples,
    size_t frames
) {
    if (queue->input_frames + frames > FT270_AUDIO_QUEUE_FRAMES) {
        return false;
    }
    for (size_t index = 0; index < frames * 2; ++index) {
        queue->input[queue->input_frames * 2 + index] = samples[index];
    }
    queue->input_frames += frames;
    return true;
}

void ft270_audio_queue_take_block(
    const struct ft270_audio_queue *queue,
    int16_t *block
) {
    for (size_t index = 0; index < FT270_AUDIO_BLOCK_FRAMES * 2; ++index) {
        block[index] = queue->input[index];
    }
}

void ft270_audio_queue_consume_input(
    struct ft270_audio_queue *queue,
    size_t frames
) {
    size_t remaining = queue->input_frames > frames
        ? queue->input_frames - frames
        : 0;
    for (size_t index = 0; index < remaining * 2; ++index) {
        queue->input[index] = queue->input[index + frames * 2];
    }
    queue->input_frames = remaining;
}

bool ft270_audio_queue_append_output(
    struct ft270_audio_queue *queue,
    const int16_t *mono,
    size_t frames
) {
    if (queue->output_frames + frames > FT270_AUDIO_QUEUE_FRAMES) {
        return false;
    }
    for (size_t index = 0; index < frames; ++index) {
        int16_t sample = mono[index];
        queue->output[(queue->output_frames + index) * 2] = sample;
        queue->output[(queue->output_frames + index) * 2 + 1] = sample;
    }
    queue->output_frames += frames;
    return true;
}

void ft270_audio_queue_render(
    struct ft270_audio_queue *queue,
    int16_t *destination,
    size_t frames
) {
    size_t available = queue->output_frames < frames
        ? queue->output_frames
        : frames;
    for (size_t index = 0; index < available * 2; ++index) {
        destination[index] = queue->output[index];
    }
    for (size_t index = available * 2; index < frames * 2; ++index) {
        destination[index] = 0;
    }
    if (available == frames) {
        size_t remaining = queue->output_frames - frames;
        for (size_t index = 0; index < remaining * 2; ++index) {
            queue->output[index] = queue->output[index + frames * 2];
        }
        queue->output_frames = remaining;
    } else {
        queue->output_frames = 0;
    }
}
