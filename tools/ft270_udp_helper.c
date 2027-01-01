typedef unsigned int u32;
typedef unsigned short u16;
typedef unsigned char u8;
typedef long s32;

static long sc6(long n, long a, long b, long c, long d, long e, long f) {
    register long r0 asm("r0") = a;
    register long r1 asm("r1") = b;
    register long r2 asm("r2") = c;
    register long r3 asm("r3") = d;
    register long r4 asm("r4") = e;
    register long r5 asm("r5") = f;
    register long r7 asm("r7") = n;
    asm volatile("svc #0" : "+r"(r0)
                 : "r"(r1), "r"(r2), "r"(r3), "r"(r4), "r"(r5), "r"(r7)
                 : "memory");
    return r0;
}
static long sc5(long n, long a, long b, long c, long d, long e) { return sc6(n,a,b,c,d,e,0); }
static long sys_write(int fd, const void *buf, long len) { return sc6(4, (long)fd, (long)buf, len, 0, 0, 0); }
static long sys_close(int fd) { return sc6(6, fd, 0, 0, 0, 0, 0); }
static long sys_socket(int d, int t, int p) { return sc6(281, d, t, p, 0, 0, 0); }
static long sys_bind(int fd, void *sa, int len) { return sc6(282, fd, (long)sa, len, 0, 0, 0); }
static long sys_sendto(int fd, void *buf, int len, void *sa, int alen) { return sc6(290, fd, (long)buf, len, 0, (long)sa, alen); }
static long sys_recvfrom(int fd, void *buf, int len, void *sa, int *alen) { return sc6(292, fd, (long)buf, len, 0, (long)sa, (long)alen); }
static long sys_setsockopt(int fd, int level, int opt, void *val, int len) { return sc6(294, fd, level, opt, (long)val, len, 0); }

typedef struct __attribute__((packed)) { u16 family; u16 port; u32 addr; char zero[8]; } sockaddr_in;
typedef struct { long sec; long usec; } timeval32;

static int slen(const char *s) { int n = 0; while (s[n]) n++; return n; }
static int streq(const char *a, const char *b) { while (*a && *a == *b) { a++; b++; } return *a == *b; }
static int to_int(const char *s) { int n = 0; while (*s >= '0' && *s <= '9') { n = n * 10 + (*s - '0'); s++; } return n; }
static int hexval(char c) { if (c >= '0' && c <= '9') return c - '0'; if (c >= 'a' && c <= 'f') return c - 'a' + 10; if (c >= 'A' && c <= 'F') return c - 'A' + 10; return -1; }
static void puts_raw(const char *s) { sys_write(1, s, slen(s)); }
static void put_int(int v) { char b[16]; int i = 0; if (v < 0) { sys_write(1, "-", 1); v = -v; } if (!v) { sys_write(1, "0", 1); return; } while (v > 0) { int q = 0; int r = v; while (r >= 10) { r -= 10; q++; } b[i++] = (char)('0' + r); v = q; } while (i--) sys_write(1, &b[i], 1); }
static void put_hex(const u8 *buf, int len) { const char *h = "0123456789abcdef"; char o[2]; for (int i = 0; i < len; i++) { o[0] = h[buf[i] >> 4]; o[1] = h[buf[i] & 15]; sys_write(1, o, 2); } }

static u16 htons16(u16 p) { return (u16)((p >> 8) | (p << 8)); }
static int parse_hex(const char *s, u8 *out, int max) { int n = 0; while (*s && n < max) { int a = hexval(*s++); if (a < 0) break; int b = hexval(*s++); if (b < 0) break; out[n++] = (u8)((a << 4) | b); } return n; }

int c_main(int argc, char **argv) {
    if (argc < 4) { puts_raw("ERR usage\n"); return 1; }
    int fd = (int)sys_socket(2, 2, 0);
    if (fd < 0) { puts_raw("ERR socket "); put_int(fd); puts_raw("\n"); return 1; }
    if (streq(argv[1], "request")) {
        int remote = to_int(argv[2]);
        int local = to_int(argv[3]);
        int timeout = argc > 4 ? to_int(argv[4]) : 500;
        if (timeout < 1) timeout = 1;
        sockaddr_in bind_sa; for (int i = 0; i < 16; i++) ((char*)&bind_sa)[i] = 0;
        bind_sa.family = 2; bind_sa.port = htons16((u16)local); bind_sa.addr = 0;
        long br = sys_bind(fd, &bind_sa, 16);
        if (br < 0) { puts_raw("ERR bind "); put_int((int)br); puts_raw("\n"); return 1; }
        timeval32 tv; int tsec = 0; int tms = timeout; while (tms >= 1000) { tms -= 1000; tsec++; } tv.sec = tsec; tv.usec = tms * 1000;
        sys_setsockopt(fd, 1, 20, &tv, sizeof(tv));
        sockaddr_in dst; for (int i = 0; i < 16; i++) ((char*)&dst)[i] = 0;
        dst.family = 2; dst.port = htons16((u16)remote); dst.addr = 0x0100007f;
        u8 payload[512]; int plen = argc > 5 ? parse_hex(argv[5], payload, sizeof(payload)) : 0;
        long sr = sys_sendto(fd, payload, plen, &dst, 16);
        if (sr < 0) { puts_raw("ERR send "); put_int((int)sr); puts_raw("\n"); return 1; }
        if (timeout == 1 && argc <= 4) { puts_raw("SENT\n"); sys_close(fd); return 0; }
        sockaddr_in src; int sl = 16; u8 rbuf[1024];
        long rr = sys_recvfrom(fd, rbuf, sizeof(rbuf), &src, &sl);
        if (rr < 0) { if (rr == -11 || rr == -35) puts_raw("TIMEOUT\n"); else { puts_raw("ERR recv "); put_int((int)rr); puts_raw("\n"); } sys_close(fd); return 0; }
        puts_raw("OK "); put_int((int)htons16(src.port)); puts_raw(" "); put_hex(rbuf, (int)rr); puts_raw("\n");
        sys_close(fd); return 0;
    }
    if (streq(argv[1], "serve")) {
        int port = to_int(argv[2]);
        int timeout = argc > 3 ? to_int(argv[3]) : 3000;
        sockaddr_in sa; for (int i = 0; i < 16; i++) ((char*)&sa)[i] = 0;
        sa.family = 2; sa.port = htons16((u16)port); sa.addr = 0;
        long br = sys_bind(fd, &sa, 16);
        if (br < 0) { puts_raw("ERR bind "); put_int((int)br); puts_raw("\n"); return 1; }
        timeval32 tv; int tsec = 0; int tms = timeout; while (tms >= 1000) { tms -= 1000; tsec++; } tv.sec = tsec; tv.usec = tms * 1000;
        sys_setsockopt(fd, 1, 20, &tv, sizeof(tv));
        sockaddr_in src; int sl = 16; u8 rbuf[1024];
        long rr = sys_recvfrom(fd, rbuf, sizeof(rbuf), &src, &sl);
        if (rr < 0) { puts_raw("TIMEOUT\n"); sys_close(fd); return 0; }
        puts_raw("RX "); put_int((int)htons16(src.port)); puts_raw(" "); put_hex(rbuf, (int)rr); puts_raw("\n");
        u8 reply[512]; int rlen = argc > 4 ? parse_hex(argv[4], reply, sizeof(reply)) : 0;
        if (rlen > 0) sys_sendto(fd, reply, rlen, &src, 16);
        sys_close(fd); return 0;
    }
    puts_raw("ERR command\n"); sys_close(fd); return 1;
}
