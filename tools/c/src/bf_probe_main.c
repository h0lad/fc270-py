#include "ft270/entry.h"

#include "ft270/bf_api.h"
#include "ft270/bf_probe.h"
#include "ft270/console.h"
#include "ft270/text.h"

#include <stdint.h>

int ft270_main(int argc, char **argv) {
    uint32_t sample_rate = 16000;
    uint32_t geometry = 100;
    uint32_t noise_mode = 0;
    uint32_t noise_estimation = 0;
    uint32_t gain_bits = 0x3f000000u;

    if (argc > 1 && ft270_text_starts_with(argv[1], "sweep")) {
        ft270_probe_sweep(gain_bits);
        return 0;
    }
    if (argc > 1 && ft270_text_starts_with(argv[1], "dir")) {
        if (argc > 2) {
            sample_rate = (uint32_t)ft270_parse_i32(argv[2]);
        }
        if (argc > 3) {
            geometry = (uint32_t)ft270_parse_i32(argv[3]);
        }
        ft270_probe_directivity(sample_rate, geometry);
        return 0;
    }
    if (argc > 1) {
        sample_rate = (uint32_t)ft270_parse_i32(argv[1]);
    }
    if (argc > 2) {
        geometry = (uint32_t)ft270_parse_i32(argv[2]);
    }
    if (argc > 3) {
        noise_mode = (uint32_t)ft270_parse_i32(argv[3]);
    }
    if (argc > 4) {
        noise_estimation = (uint32_t)ft270_parse_i32(argv[4]);
    }
    if (argc > 5) {
        gain_bits = (uint32_t)ft270_parse_i32(argv[5]);
    }
    ft270_console_puts("BF probe start\n");
    ft270_console_puts("size=");
    ft270_console_put_i32((int32_t)IaaBf_GetBufferSize());
    ft270_console_puts("\n");
    ft270_probe_single(
        sample_rate,
        geometry,
        noise_mode,
        noise_estimation,
        gain_bits
    );
    ft270_console_puts("done\n");
    return 0;
}
