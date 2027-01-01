#include "ft270/log.h"

#include "ft270/console.h"
#include "ft270/syscall.h"

void ft270_log_line(const char *label, int32_t value) {
    long fd = ft270_sys_open("/tmp/bf_shim.log", 0x441, 0644);
    if (fd < 0) {
        return;
    }
    int32_t file_fd = (int32_t)fd;

    ft270_console_text(file_fd, label);
    ft270_console_text(file_fd, "=");
    ft270_console_i32(file_fd, value);
    ft270_console_text(file_fd, "\n");
    (void)ft270_sys_close(file_fd);
}
