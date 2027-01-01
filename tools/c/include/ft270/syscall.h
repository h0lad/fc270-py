#pragma once

#include <stddef.h>
#include <stdint.h>

enum ft270_syscall_number : long {
    FT270_SYS_READ = 3,
    FT270_SYS_WRITE = 4,
    FT270_SYS_OPEN = 5,
    FT270_SYS_CLOSE = 6,
    FT270_SYS_MPROTECT = 125,
    FT270_SYS_SOCKET = 281,
    FT270_SYS_BIND = 282,
    FT270_SYS_SENDTO = 290,
    FT270_SYS_RECVFROM = 292,
    FT270_SYS_SETSOCKOPT = 294,
    FT270_SYS_ARM_CACHEFLUSH = 0x0f0002,
};

[[nodiscard]] long ft270_syscall6(
    long number,
    long arg0,
    long arg1,
    long arg2,
    long arg3,
    long arg4,
    long arg5
);
[[nodiscard]] long ft270_sys_read(int32_t fd, void *buffer, size_t length);
[[nodiscard]] long ft270_sys_write(int32_t fd, const void *buffer, size_t length);
[[nodiscard]] long ft270_sys_open(const char *path, int32_t flags, uint32_t mode);
[[nodiscard]] long ft270_sys_close(int32_t fd);
[[nodiscard]] long ft270_sys_mprotect(void *address, size_t length, int32_t protection);
[[nodiscard]] long ft270_sys_arm_cacheflush(void *start, void *end);
[[nodiscard]] long ft270_sys_socket(int32_t domain, int32_t type, int32_t protocol);
[[nodiscard]] long ft270_sys_bind(int32_t fd, const void *address, int32_t length);
[[nodiscard]] long ft270_sys_sendto(
    int32_t fd,
    const void *buffer,
    size_t length,
    const void *address,
    int32_t address_length
);
[[nodiscard]] long ft270_sys_recvfrom(
    int32_t fd,
    void *buffer,
    size_t length,
    void *address,
    int32_t *address_length
);
[[nodiscard]] long ft270_sys_setsockopt(
    int32_t fd,
    int32_t level,
    int32_t option,
    const void *value,
    int32_t value_length
);
