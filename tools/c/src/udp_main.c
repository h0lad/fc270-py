#include "ft270/entry.h"

#include "ft270/console.h"
#include "ft270/syscall.h"
#include "ft270/text.h"
#include "ft270/udp.h"

#include <stdint.h>

static struct ft270_sockaddr_in ft270_loopback(uint16_t port) {
    struct ft270_sockaddr_in address;

    address.family = 2;
    address.port = ft270_swap16(port);
    address.address = 0x0100007fu;
    for (size_t index = 0; index < sizeof(address.zero); ++index) {
        address.zero[index] = 0;
    }
    return address;
}

static int ft270_request(int argc, char **argv, int32_t fd) {
    uint16_t remote_port = (uint16_t)ft270_parse_i32(argv[2]);
    uint16_t local_port = (uint16_t)ft270_parse_i32(argv[3]);
    int32_t timeout_ms = argc > 4 ? ft270_parse_i32(argv[4]) : 500;
    uint8_t payload[512];
    uint8_t response[1024];
    size_t payload_length = 0;
    struct ft270_sockaddr_in destination;
    struct ft270_sockaddr_in source;

    if (timeout_ms < 1) {
        timeout_ms = 1;
    }
    long bind_result = ft270_udp_bind(fd, local_port);
    if (bind_result < 0) {
        ft270_console_puts("ERR bind ");
        ft270_console_put_i32((int32_t)bind_result);
        ft270_console_puts("\n");
        return 1;
    }
    ft270_udp_set_timeout(fd, timeout_ms);
    destination = ft270_loopback(remote_port);
    if (argc > 5) {
        payload_length = ft270_parse_hex(argv[5], payload, sizeof(payload));
    }
    long send_result = ft270_udp_send(fd, payload, payload_length, &destination);
    if (send_result < 0) {
        ft270_console_puts("ERR send ");
        ft270_console_put_i32((int32_t)send_result);
        ft270_console_puts("\n");
        return 1;
    }
    if (timeout_ms == 1 && argc <= 4) {
        ft270_console_puts("SENT\n");
        return 0;
    }
    long received = ft270_udp_receive(fd, response, sizeof(response), &source);
    if (received < 0) {
        if (received == -11 || received == -35) {
            ft270_console_puts("TIMEOUT\n");
        } else {
            ft270_console_puts("ERR recv ");
            ft270_console_put_i32((int32_t)received);
            ft270_console_puts("\n");
        }
        return 0;
    }
    ft270_console_puts("OK ");
    ft270_console_put_i32((int32_t)ft270_swap16(source.port));
    ft270_console_puts(" ");
    ft270_console_put_hex(response, (size_t)received);
    ft270_console_puts("\n");
    return 0;
}

static int ft270_serve(int argc, char **argv, int32_t fd) {
    uint16_t port = (uint16_t)ft270_parse_i32(argv[2]);
    int32_t timeout_ms = argc > 3 ? ft270_parse_i32(argv[3]) : 3000;
    struct ft270_sockaddr_in source;
    uint8_t request[1024];
    uint8_t reply[512];
    size_t reply_length = 0;

    long bind_result = ft270_udp_bind(fd, port);
    if (bind_result < 0) {
        ft270_console_puts("ERR bind ");
        ft270_console_put_i32((int32_t)bind_result);
        ft270_console_puts("\n");
        return 1;
    }
    ft270_udp_set_timeout(fd, timeout_ms);
    long received = ft270_udp_receive(fd, request, sizeof(request), &source);
    if (received < 0) {
        ft270_console_puts("TIMEOUT\n");
        return 0;
    }
    ft270_console_puts("RX ");
    ft270_console_put_i32((int32_t)ft270_swap16(source.port));
    ft270_console_puts(" ");
    ft270_console_put_hex(request, (size_t)received);
    ft270_console_puts("\n");
    if (argc > 4) {
        reply_length = ft270_parse_hex(argv[4], reply, sizeof(reply));
    }
    if (reply_length > 0) {
        (void)ft270_udp_send(fd, reply, reply_length, &source);
    }
    return 0;
}

int ft270_main(int argc, char **argv) {
    if (argc < 4) {
        ft270_console_puts("ERR usage\n");
        return 1;
    }
    int32_t fd = ft270_udp_socket();
    if (fd < 0) {
        ft270_console_puts("ERR socket ");
        ft270_console_put_i32(fd);
        ft270_console_puts("\n");
        return 1;
    }
    int result = 1;
    if (ft270_text_equal(argv[1], "request")) {
        result = ft270_request(argc, argv, fd);
    } else if (ft270_text_equal(argv[1], "serve")) {
        result = ft270_serve(argc, argv, fd);
    } else {
        ft270_console_puts("ERR command\n");
    }
    (void)ft270_sys_close(fd);
    return result;
}
