#include "ft270/syscall.h"

#include <stdint.h>

[[nodiscard]] long ft270_syscall6(
    long number,
    long arg0,
    long arg1,
    long arg2,
    long arg3,
    long arg4,
    long arg5
) {
    register long r0 __asm__("r0") = arg0;
    register long r1 __asm__("r1") = arg1;
    register long r2 __asm__("r2") = arg2;
    register long r3 __asm__("r3") = arg3;
    register long r4 __asm__("r4") = arg4;
    register long r5 __asm__("r5") = arg5;
    register long r7 __asm__("r7") = number;

    __asm__ volatile(
        "svc #0"
        : "+r"(r0)
        : "r"(r1), "r"(r2), "r"(r3), "r"(r4), "r"(r5), "r"(r7)
        : "memory"
    );
    return r0;
}

[[nodiscard]] long ft270_sys_read(int32_t fd, void *buffer, size_t length) {
    return ft270_syscall6(
        FT270_SYS_READ,
        (long)fd,
        (long)(uintptr_t)buffer,
        (long)length,
        0,
        0,
        0
    );
}

[[nodiscard]] long ft270_sys_write(int32_t fd, const void *buffer, size_t length) {
    return ft270_syscall6(
        FT270_SYS_WRITE,
        (long)fd,
        (long)(uintptr_t)buffer,
        (long)length,
        0,
        0,
        0
    );
}

[[nodiscard]] long ft270_sys_open(const char *path, int32_t flags, uint32_t mode) {
    return ft270_syscall6(
        FT270_SYS_OPEN,
        (long)(uintptr_t)path,
        (long)flags,
        (long)mode,
        0,
        0,
        0
    );
}

[[nodiscard]] long ft270_sys_close(int32_t fd) {
    return ft270_syscall6(FT270_SYS_CLOSE, (long)fd, 0, 0, 0, 0, 0);
}

[[nodiscard]] long ft270_sys_mprotect(void *address, size_t length, int32_t protection) {
    return ft270_syscall6(
        FT270_SYS_MPROTECT,
        (long)(uintptr_t)address,
        (long)length,
        (long)protection,
        0,
        0,
        0
    );
}

[[nodiscard]] long ft270_sys_arm_cacheflush(void *start, void *end) {
    return ft270_syscall6(
        FT270_SYS_ARM_CACHEFLUSH,
        (long)(uintptr_t)start,
        (long)(uintptr_t)end,
        0,
        0,
        0,
        0
    );
}

[[nodiscard]] long ft270_sys_socket(int32_t domain, int32_t type, int32_t protocol) {
    return ft270_syscall6(
        FT270_SYS_SOCKET,
        (long)domain,
        (long)type,
        (long)protocol,
        0,
        0,
        0
    );
}

[[nodiscard]] long ft270_sys_bind(int32_t fd, const void *address, int32_t length) {
    return ft270_syscall6(
        FT270_SYS_BIND,
        (long)fd,
        (long)(uintptr_t)address,
        (long)length,
        0,
        0,
        0
    );
}

[[nodiscard]] long ft270_sys_sendto(
    int32_t fd,
    const void *buffer,
    size_t length,
    const void *address,
    int32_t address_length
) {
    return ft270_syscall6(
        FT270_SYS_SENDTO,
        (long)fd,
        (long)(uintptr_t)buffer,
        (long)length,
        0,
        (long)(uintptr_t)address,
        (long)address_length
    );
}

[[nodiscard]] long ft270_sys_recvfrom(
    int32_t fd,
    void *buffer,
    size_t length,
    void *address,
    int32_t *address_length
) {
    return ft270_syscall6(
        FT270_SYS_RECVFROM,
        (long)fd,
        (long)(uintptr_t)buffer,
        (long)length,
        0,
        (long)(uintptr_t)address,
        (long)(uintptr_t)address_length
    );
}

[[nodiscard]] long ft270_sys_setsockopt(
    int32_t fd,
    int32_t level,
    int32_t option,
    const void *value,
    int32_t value_length
) {
    return ft270_syscall6(
        FT270_SYS_SETSOCKOPT,
        (long)fd,
        (long)level,
        (long)option,
        (long)(uintptr_t)value,
        (long)value_length,
        0
    );
}
