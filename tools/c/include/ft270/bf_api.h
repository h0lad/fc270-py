#pragma once

#include <stdint.h>

struct ft270_bf_init_attr {
    uint32_t point_number;
    uint32_t sample_rate;
    uint32_t geometry;
    uint32_t microphone_count;
};

struct ft270_bf_config {
    uint32_t field0;
    int32_t level;
    uint32_t noise_suppression_mode;
    uint32_t noise_estimation;
    float output_gain;
};

struct ft270_ssl_init_attr {
    uint32_t point_number;
    uint32_t sample_rate;
    uint32_t microphone_distance;
    uint32_t bf_mode;
};

struct ft270_ssl_config {
    uint32_t temperature;
    int32_t sensitivity;
    uint32_t mode;
};

union ft270_float_bits {
    uint32_t bits;
    float value;
};

static_assert(sizeof(struct ft270_bf_init_attr) == 16);
static_assert(sizeof(struct ft270_bf_config) == 20);
static_assert(sizeof(struct ft270_ssl_init_attr) == 16);
static_assert(sizeof(struct ft270_ssl_config) == 12);
static_assert(sizeof(union ft270_float_bits) == 4);

extern uint32_t IaaBf_GetBufferSize(void);
extern void *IaaBf_Init(void *work_buffer, const void *init_attr);
extern int IaaBf_Config(void *handle, const void *config_attr);
extern int IaaBf_Run(void *handle, int16_t *pcm, int32_t *angle);
extern int IaaBf_Free(void *handle);
extern int IaaSsl_GetBufferSize(void);
extern void *IaaSsl_Init(void *work_buffer, const void *init_attr);
extern void *IaaSsl_Config(void *handle, const void *config_attr);
extern int IaaSsl_Run(void *handle, int16_t *pcm);
extern int IaaSsl_Get_Direction(void *handle);
