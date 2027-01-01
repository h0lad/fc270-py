#include "ft270/bf_shim.h"

#include "ft270/bf_runtime.h"
#include "ft270/log.h"
#include "ft270/vhd_patch.h"

#include <stdbool.h>
#include <stddef.h>
#include <stdint.h>

extern void *dlsym(void *handle, const char *symbol);

typedef int (*ft270_getframe_fn)(int, unsigned int, void *, void *, int);

union ft270_symbol {
    void *object;
    ft270_getframe_fn function;
};

static ft270_getframe_fn real_getframe;
static void *const ft270_rtld_next = (void *)(uintptr_t)-1;

static void ft270_log_first_frame(const struct ft270_mi_ai_frame *frame) {
    ft270_log_line("frame_bytes", (int32_t)frame->byte_length);
    ft270_log_line("frame_ptr_nonzero", frame->pcm != nullptr ? 1 : 0);
}

__attribute__((constructor)) static void ft270_shim_constructor(void) {
    if (ft270_is_vhd_app()) {
        ft270_patch_vhd_app();
    }
}

int MI_AI_GetFrame(
    int device,
    unsigned int channel,
    void *frame,
    void *extra,
    int timeout
) {
    if (real_getframe == nullptr) {
        union ft270_symbol symbol = {
            .object = dlsym(ft270_rtld_next, "MI_AI_GetFrame"),
        };
        real_getframe = symbol.function;
        ft270_log_line("dlsym_real", real_getframe != nullptr ? 1 : 0);
    }
    if (real_getframe == nullptr) {
        return -1;
    }
    int result = real_getframe(device, channel, frame, extra, timeout);
    if (result != 0 || frame == nullptr) {
        return result;
    }
    ft270_runtime_record_frame();
    const struct ft270_mi_ai_frame *view = frame;
    struct ft270_runtime_stats stats;
    ft270_runtime_get_stats(&stats);
    if (stats.frame_calls <= 4) {
        ft270_log_first_frame(view);
    }
    if (view->pcm != nullptr && view->byte_length >= 512) {
        ft270_runtime_process(view->pcm, view->byte_length);
        ft270_runtime_get_stats(&stats);
    }
    if (stats.frame_calls == 50 || stats.frame_calls == 500 || stats.frame_calls == 5000) {
        ft270_log_line("frame_calls", (int32_t)stats.frame_calls);
        ft270_log_line("bf_calls", (int32_t)stats.bf_calls);
        ft270_log_line("out_frames", (int32_t)stats.output_frames);
    }
    return result;
}
