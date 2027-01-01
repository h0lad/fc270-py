#include "ft270/bf_runtime.h"

#include "ft270/audio_queue.h"
#include "ft270/bf_api.h"
#include "ft270/log.h"

#include <stdalign.h>
#include <stdbool.h>
#include <stddef.h>
#include <stdint.h>

static alignas(16) uint8_t bf_work_buffer[0x50000];
static alignas(16) uint8_t ssl_work_buffer[0x50000];
static struct ft270_audio_queue audio_queue;
static void *bf_handle;
static void *ssl_handle;
static bool bf_init_failed;
static bool ssl_init_failed;
static uint32_t sample_rate = 48000;
static uint32_t bf_calls;
static uint32_t ssl_calls;
static uint32_t frame_calls;
static constexpr uint32_t geometry = 100;
static constexpr uint32_t ssl_distance = 100;
static constexpr uint32_t ssl_temperature = 25;
static constexpr int32_t ssl_sensitivity = -40;

void ft270_runtime_record_frame(void) {
    ++frame_calls;
}

static void ft270_zero_buffer(void *buffer, size_t length) {
    uint8_t *bytes = buffer;
    for (size_t index = 0; index < length; ++index) {
        bytes[index] = 0;
    }
}

static void ft270_initialize_ssl(void) {
    if (ssl_handle != nullptr || ssl_init_failed) {
        return;
    }
    int32_t buffer_size = IaaSsl_GetBufferSize();
    ft270_log_line("ssl_size", buffer_size);
    if (buffer_size <= 0 || (size_t)buffer_size > sizeof(ssl_work_buffer)) {
        ssl_init_failed = true;
        ft270_log_line("ssl_size_error", buffer_size);
        return;
    }
    ft270_zero_buffer(ssl_work_buffer, (size_t)buffer_size);
    struct ft270_ssl_init_attr attr = {
        .point_number = 128,
        .sample_rate = sample_rate,
        .microphone_distance = ssl_distance,
        .bf_mode = 0,
    };
    void *handle = IaaSsl_Init(ssl_work_buffer, &attr);
    if (handle == nullptr) {
        ssl_init_failed = true;
        ft270_log_line("ssl_init_failed", 0);
        return;
    }
    struct ft270_ssl_config config = {
        .temperature = ssl_temperature,
        .sensitivity = ssl_sensitivity,
        .mode = 0,
    };
    if (IaaSsl_Config(handle, &config) == nullptr) {
        ssl_init_failed = true;
        ft270_log_line("ssl_config_failed", 0);
        return;
    }
    ssl_handle = handle;
    ft270_log_line("ssl_init_ok", (int32_t)sample_rate);
}

static void ft270_initialize_bf(void) {
    if (bf_handle != nullptr || bf_init_failed) {
        return;
    }
    uint32_t buffer_size = IaaBf_GetBufferSize();
    if (buffer_size == 0 || buffer_size > sizeof(bf_work_buffer)) {
        bf_init_failed = true;
        ft270_log_line("bf_size_error", (int32_t)buffer_size);
        return;
    }
    ft270_zero_buffer(bf_work_buffer, buffer_size);
    struct ft270_bf_init_attr init_attr = {
        .point_number = 128,
        .sample_rate = sample_rate,
        .geometry = geometry,
        .microphone_count = 2,
    };
    void *handle = IaaBf_Init(bf_work_buffer, &init_attr);
    if (handle == nullptr) {
        bf_init_failed = true;
        ft270_log_line("bf_init_failed", 0);
        return;
    }
    union ft270_float_bits gain = { .bits = 0x3f000000u };
    struct ft270_bf_config config = {
        .field0 = 0,
        .level = 0,
        .noise_suppression_mode = 0,
        .noise_estimation = 0,
        .output_gain = gain.value,
    };
    if (IaaBf_Config(handle, &config) == 0) {
        bf_init_failed = true;
        ft270_log_line("bf_config_failed", 0);
        return;
    }
    bf_handle = handle;
    ft270_log_line("bf_init_ok_sr", (int32_t)sample_rate);
    ft270_initialize_ssl();
}

static void ft270_process_block(void) {
    int16_t block[FT270_AUDIO_BLOCK_FRAMES * 2];
    ft270_audio_queue_take_block(&audio_queue, block);
    if (ssl_handle != nullptr) {
        int16_t ssl_block[FT270_AUDIO_BLOCK_FRAMES * 2];
        for (size_t index = 0; index < FT270_AUDIO_BLOCK_FRAMES * 2; ++index) {
            ssl_block[index] = block[index];
        }
        (void)IaaSsl_Run(ssl_handle, ssl_block);
        ++ssl_calls;
        if ((ssl_calls % 1000u) == 1u) {
            ft270_log_line("ssl_dir", IaaSsl_Get_Direction(ssl_handle));
        }
    }
    int32_t angle = -0x8000;
    int result = IaaBf_Run(bf_handle, block, &angle);
    ++bf_calls;
    if (result != 0) {
        ft270_log_line("bf_run_failed", result);
        ft270_audio_queue_consume_input(&audio_queue, FT270_AUDIO_BLOCK_FRAMES);
        return;
    }
    if (!ft270_audio_queue_append_output(
            &audio_queue,
            block,
            FT270_AUDIO_BLOCK_FRAMES
        )) {
        ft270_log_line(
            "out_overflow",
            (int32_t)(audio_queue.output_frames + FT270_AUDIO_BLOCK_FRAMES)
        );
        audio_queue.output_frames = 0;
        (void)ft270_audio_queue_append_output(
            &audio_queue,
            block,
            FT270_AUDIO_BLOCK_FRAMES
        );
    }
    ft270_audio_queue_consume_input(&audio_queue, FT270_AUDIO_BLOCK_FRAMES);
}

void ft270_runtime_process(int16_t *buffer, size_t bytes) {
    if (bytes < 512 || bytes > 16384 || (bytes & 3u) != 0) {
        ft270_log_line("skip_bytes", (int32_t)bytes);
        return;
    }
    size_t frames = bytes / 4;
    if (frames == 0) {
        return;
    }
    uint32_t inferred_rate = (uint32_t)frames * 100u;
    if (inferred_rate >= 8000u && inferred_rate <= 48000u) {
        sample_rate = inferred_rate;
    }
    ft270_initialize_bf();
    if (bf_handle == nullptr) {
        return;
    }
    if (!ft270_audio_queue_append(&audio_queue, buffer, frames)) {
        ft270_log_line(
            "in_overflow",
            (int32_t)(audio_queue.input_frames + frames)
        );
        audio_queue.input_frames = 0;
        if (!ft270_audio_queue_append(&audio_queue, buffer, frames)) {
            return;
        }
    }
    while (audio_queue.input_frames >= FT270_AUDIO_BLOCK_FRAMES) {
        ft270_process_block();
    }
    ft270_audio_queue_render(&audio_queue, buffer, frames);
}

void ft270_runtime_get_stats(struct ft270_runtime_stats *stats) {
    stats->frame_calls = frame_calls;
    stats->bf_calls = bf_calls;
    stats->ssl_calls = ssl_calls;
    stats->output_frames = audio_queue.output_frames;
}
