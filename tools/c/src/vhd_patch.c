#include "ft270/vhd_patch.h"

#include "ft270/log.h"
#include "ft270/syscall.h"

#include <stddef.h>
#include <stdint.h>

static constexpr uintptr_t ft270_patch_addresses[] = { 0x6a566u, 0x4a474u };
static constexpr uint8_t ft270_return_zero[] = { 0x00, 0x20, 0x70, 0x47 };
static constexpr char ft270_app_name[] = "vhd_app";

bool ft270_is_vhd_app(void) {
    char command_line[128];
    long fd = ft270_sys_open("/proc/self/cmdline", 0, 0);
    if (fd < 0) {
        return false;
    }
    long length = ft270_sys_read((int32_t)fd, command_line, sizeof(command_line) - 1);
    (void)ft270_sys_close((int32_t)fd);
    if (length <= 0) {
        return false;
    }
    command_line[length] = '\0';
    for (long start = 0; start + 7 <= length; ++start) {
        size_t matched = 0;
        while (matched < 7 && command_line[start + (long)matched] == ft270_app_name[matched]) {
            ++matched;
        }
        if (matched == 7) {
            return true;
        }
    }
    return false;
}

void ft270_patch_vhd_app(void) {
    for (size_t index = 0; index < sizeof(ft270_patch_addresses) / sizeof(ft270_patch_addresses[0]); ++index) {
        uintptr_t address = ft270_patch_addresses[index];
        uintptr_t page = address & ~(uintptr_t)0xfffu;
        long result = ft270_sys_mprotect(
            (void *)page,
            8192,
            7
        );
        ft270_log_line(result == 0 ? "mprotect_ok" : "mprotect_err", (int32_t)result);
        uint8_t *target = (uint8_t *)address;
        for (size_t byte = 0; byte < sizeof(ft270_return_zero); ++byte) {
            target[byte] = ft270_return_zero[byte];
        }
        (void)ft270_sys_arm_cacheflush(
            (void *)address,
            (void *)(address + sizeof(ft270_return_zero))
        );
    }
    ft270_log_line("patched_vhd_app", 1);
}
