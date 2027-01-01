#pragma once

#include <stdint.h>

void ft270_probe_single(
    uint32_t sample_rate,
    uint32_t geometry,
    uint32_t noise_mode,
    uint32_t noise_estimation,
    uint32_t gain_bits
);
void ft270_probe_sweep(uint32_t gain_bits);
void ft270_probe_directivity(uint32_t sample_rate, uint32_t geometry);
