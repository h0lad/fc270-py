#include "ft270/udp.h"

#include "ft270/syscall.h"
#include "ft270/text.h"

static void ft270_zero_memory(void *memory, size_t length) {
    uint8_t *bytes = memory;
    for (size_t index = 0; index < length; ++index) {
        bytes[index] = 0;
    }
}

[[nodiscard]] int32_t ft270_udp_socket(void) {
    return (int32_t)ft270_sys_socket(2, 2, 0);
}

[[nodiscard]] long ft270_udp_bind(int32_t fd, uint16_t port) {
    struct ft270_sockaddr_in address;

    ft270_zero_memory(&address, sizeof(address));
    address.family = 2;
    address.port = ft270_swap16(port);
    address.address = 0;
    return ft270_sys_bind(fd, &address, (int32_t)sizeof(address));
}

void ft270_udp_set_timeout(int32_t fd, int32_t timeout_ms) {
    struct ft270_timeval timeout;
    int32_t remaining = timeout_ms;
    int32_t seconds = 0;

    while (remaining >= 1000) {
        remaining -= 1000;
        ++seconds;
    }
    timeout.seconds = seconds;
    timeout.microseconds = (long)remaining * 1000L;
    (void)ft270_sys_setsockopt(
        fd,
        1,
        20,
        &timeout,
        (int32_t)sizeof(timeout)
    );
}

[[nodiscard]] long ft270_udp_send(
    int32_t fd,
    const uint8_t *data,
    size_t length,
    const struct ft270_sockaddr_in *destination
) {
    return ft270_sys_sendto(
        fd,
        data,
        length,
        destination,
        (int32_t)sizeof(*destination)
    );
}

[[nodiscard]] long ft270_udp_receive(
    int32_t fd,
    uint8_t *buffer,
    size_t capacity,
    struct ft270_sockaddr_in *source
) {
    int32_t source_length = (int32_t)sizeof(*source);
    long received = ft270_sys_recvfrom(
        fd,
        buffer,
        capacity,
        source,
        &source_length
    );
    return received;
}
