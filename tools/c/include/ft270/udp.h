#pragma once

#include <stdbool.h>
#include <stddef.h>
#include <stdint.h>

struct ft270_sockaddr_in {
    uint16_t family;
    uint16_t port;
    uint32_t address;
    uint8_t zero[8];
} __attribute__((packed));

struct ft270_timeval {
    long seconds;
    long microseconds;
};

static_assert(sizeof(struct ft270_sockaddr_in) == 16);
static_assert(sizeof(struct ft270_timeval) == 8);

[[nodiscard]] int32_t ft270_udp_socket(void);
[[nodiscard]] long ft270_udp_bind(int32_t fd, uint16_t port);
void ft270_udp_set_timeout(int32_t fd, int32_t timeout_ms);
[[nodiscard]] long ft270_udp_send(
    int32_t fd,
    const uint8_t *data,
    size_t length,
    const struct ft270_sockaddr_in *destination
);
[[nodiscard]] long ft270_udp_receive(
    int32_t fd,
    uint8_t *buffer,
    size_t capacity,
    struct ft270_sockaddr_in *source
);
