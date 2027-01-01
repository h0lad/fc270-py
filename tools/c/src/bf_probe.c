#include "ft270/bf_probe.h"

#include "ft270/bf_api.h"
#include "ft270/console.h"

#include <stdalign.h>
#include <stddef.h>
#include <stdint.h>

static alignas(16) uint8_t work_buffer[0x50000];
static alignas(16) int16_t pcm_buffer[1024];

static void ft270_zero_work(uint32_t size) {
    for (uint32_t index = 0; index < size; ++index) {
        work_buffer[index] = 0;
    }
}

static int16_t ft270_wave(int32_t position) {
    int32_t value = position & 31;
    return (int16_t)(value < 16 ? (-5000 + value * 625) : (5000 - (value - 16) * 625));
}

static void ft270_fill_impulse_pcm(void) {
    for (int32_t index = 0; index < 128; ++index) {
        int16_t base = (index & 8) != 0 ? -6000 : 6000;
        int16_t left = (int16_t)(base + (index == 32 ? 15000 : 0));
        int16_t right = (int16_t)(base * 3 / 4 + (index == 33 ? 12000 : 0));
        pcm_buffer[2 * index] = left;
        pcm_buffer[2 * index + 1] = right;
    }
    for (size_t index = 256; index < sizeof(pcm_buffer) / sizeof(pcm_buffer[0]); ++index) {
        pcm_buffer[index] = 0;
    }
}

static void ft270_fill_wave(int32_t frame, int32_t scenario) {
    int32_t base = frame * 128;
    for (int32_t index = 0; index < 128; ++index) {
        int16_t left = ft270_wave(base + index);
        int16_t right = left;
        if (scenario == 1) {
            right = (int16_t)-left;
        } else if (scenario == 2) {
            right = ft270_wave(base + index - 4);
        } else if (scenario == 3) {
            right = 0;
        }
        pcm_buffer[2 * index] = left;
        pcm_buffer[2 * index + 1] = right;
    }
    for (size_t index = 256; index < sizeof(pcm_buffer) / sizeof(pcm_buffer[0]); ++index) {
        pcm_buffer[index] = 0;
    }
}

static int32_t ft270_sum_abs(const int16_t *samples, size_t count) {
    int32_t sum = 0;
    for (size_t index = 0; index < count; ++index) {
        int32_t value = samples[index];
        sum += value < 0 ? -value : value;
    }
    return sum;
}

static void *ft270_setup_bf(
    uint32_t sample_rate,
    uint32_t geometry,
    uint32_t noise_mode,
    uint32_t noise_estimation,
    uint32_t gain_bits
) {
    uint32_t size = IaaBf_GetBufferSize();
    if (size == 0 || size > sizeof(work_buffer)) {
        return nullptr;
    }
    ft270_zero_work(size);
    struct ft270_bf_init_attr init_attr = {
        .point_number = 0x80u,
        .sample_rate = sample_rate,
        .geometry = geometry,
        .microphone_count = 2,
    };
    void *handle = IaaBf_Init(work_buffer, &init_attr);
    if (handle == nullptr) {
        return nullptr;
    }
    union ft270_float_bits gain = { .bits = gain_bits };
    struct ft270_bf_config config = {
        .field0 = 0,
        .level = 0,
        .noise_suppression_mode = noise_mode,
        .noise_estimation = noise_estimation,
        .output_gain = gain.value,
    };
    if (IaaBf_Config(handle, &config) == 0) {
        return nullptr;
    }
    return handle;
}

void ft270_probe_single(
    uint32_t sample_rate,
    uint32_t geometry,
    uint32_t noise_mode,
    uint32_t noise_estimation,
    uint32_t gain_bits
) {
    void *handle = ft270_setup_bf(
        sample_rate,
        geometry,
        noise_mode,
        noise_estimation,
        gain_bits
    );
    ft270_console_puts("sr=");
    ft270_console_put_i32((int32_t)sample_rate);
    ft270_console_puts(" geom=");
    ft270_console_put_i32((int32_t)geometry);
    ft270_console_puts(" handle=");
    ft270_console_put_i32((int32_t)(uintptr_t)handle);
    if (handle == nullptr) {
        ft270_console_puts(" INITFAIL\n");
        return;
    }
    ft270_fill_impulse_pcm();
    int32_t before = ft270_sum_abs(pcm_buffer, 256);
    int32_t angle = -0x8000;
    int result = 0;
    for (int iteration = 0; iteration < 20; ++iteration) {
        result = IaaBf_Run(handle, pcm_buffer, &angle);
        if (result != 0) {
            break;
        }
    }
    int32_t after = ft270_sum_abs(pcm_buffer, 256);
    ft270_console_puts(" run=");
    ft270_console_put_i32(result);
    ft270_console_puts(" before=");
    ft270_console_put_i32(before);
    ft270_console_puts(" after=");
    ft270_console_put_i32(after);
    ft270_console_puts(" out=");
    for (int index = 0; index < 8; ++index) {
        ft270_console_put_i32(pcm_buffer[index]);
        ft270_console_puts(index == 7 ? "\n" : ",");
    }
    (void)IaaBf_Free(handle);
}

void ft270_probe_sweep(uint32_t gain_bits) {
    static const uint32_t rates[] = { 8000u, 16000u, 48000u };
    static const uint32_t geometries[] = { 0u, 100u, 1000u };

    for (size_t rate_index = 0; rate_index < sizeof(rates) / sizeof(rates[0]); ++rate_index) {
        for (size_t geometry_index = 0; geometry_index < sizeof(geometries) / sizeof(geometries[0]); ++geometry_index) {
            ft270_probe_single(
                rates[rate_index],
                geometries[geometry_index],
                0,
                0,
                gain_bits
            );
        }
    }
}

void ft270_probe_directivity(uint32_t sample_rate, uint32_t geometry) {
    static const char *const names[] = { "inphase", "antiphase", "delay4", "leftonly" };

    ft270_console_puts("directivity sr=");
    ft270_console_put_i32((int32_t)sample_rate);
    ft270_console_puts(" geom=");
    ft270_console_put_i32((int32_t)geometry);
    ft270_console_puts("\n");
    for (size_t scenario = 0; scenario < sizeof(names) / sizeof(names[0]); ++scenario) {
        void *handle = ft270_setup_bf(sample_rate, geometry, 0, 0, 0x3f000000u);
        if (handle == nullptr) {
            ft270_console_puts(names[scenario]);
            ft270_console_puts(" INITFAIL\n");
            return;
        }
        int32_t angle = -0x8000;
        int result = 0;
        int32_t last_sum = 0;
        for (int frame = 0; frame < 64; ++frame) {
            ft270_fill_wave(frame, (int32_t)scenario);
            result = IaaBf_Run(handle, pcm_buffer, &angle);
            if (result != 0) {
                break;
            }
            if (frame >= 56) {
                last_sum += ft270_sum_abs(pcm_buffer, 128);
            }
        }
        ft270_console_puts(names[scenario]);
        ft270_console_puts(" run=");
        ft270_console_put_i32(result);
        ft270_console_puts(" outsum=");
        ft270_console_put_i32(last_sum);
        ft270_console_puts(" out=");
        for (int index = 0; index < 4; ++index) {
            ft270_console_put_i32(pcm_buffer[index]);
            ft270_console_puts(index == 3 ? "\n" : ",");
        }
        (void)IaaBf_Free(handle);
    }
}
