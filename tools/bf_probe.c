/* Minimal dynamic ARM probe for libBF_LINUX.so on the camera.
 * Uses raw syscalls for output and directly links to the camera libBF.so.
 */
typedef unsigned int u32;
typedef unsigned short u16;
typedef unsigned char u8;
typedef signed short s16;
typedef signed int s32;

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
static long sys_write(int fd, const void *buf, long len) {
    return sc6(4, (long)fd, (long)buf, len, 0, 0, 0);
}
static int slen(const char *s) { int n = 0; while (s[n]) n++; return n; }
static void puts_raw(const char *s) { sys_write(1, s, slen(s)); }
static void put_int(int v) {
    char b[16];
    int i = 0;
    unsigned int u;
    if (v < 0) { sys_write(1, "-", 1); u = (unsigned int)(-v); } else { u = (unsigned int)v; }
    if (!u) { sys_write(1, "0", 1); return; }
    while (u > 0) { b[i++] = (char)('0' + (u % 10)); u /= 10; }
    while (i--) sys_write(1, &b[i], 1);
}
static int to_int(const char *s) {
    int n = 0;
    int sign = 1;
    if (*s == '-') { sign = -1; s++; }
    while (*s >= '0' && *s <= '9') { n = n * 10 + (*s - '0'); s++; }
    return n * sign;
}
static int pref(const char *s, const char *p) {
    while (*p) { if (*s++ != *p++) return 0; }
    return 1;
}

extern u32 IaaBf_GetBufferSize(void);
extern void *IaaBf_Init(void *workbuf, const void *init_attr);
extern int IaaBf_Config(void *handle, const void *cfg_attr);
extern int IaaBf_Run(void *handle, s16 *pcm, s32 *angle);
extern int IaaBf_Free(void *handle);

static u8 workbuf[0x50000u] __attribute__((aligned(16)));
static s16 pcm[1024] __attribute__((aligned(16)));

static void zero_work(u32 size) { for (u32 i = 0; i < size; i++) workbuf[i] = 0; }

static void fill_impulse_pcm(void) {
    for (int i = 0; i < 128; i++) {
        s16 base = ((i & 8) ? -6000 : 6000);
        s16 left = (s16)(base + ((i == 32) ? 15000 : 0));
        s16 right = (s16)(base * 3 / 4 + ((i == 33) ? 12000 : 0));
        pcm[2 * i] = left;
        pcm[2 * i + 1] = right;
    }
    for (int i = 256; i < 1024; i++) pcm[i] = 0;
}
static s16 wave_at(int t) {
    int k = t & 31;
    return (s16)(k < 16 ? (-5000 + k * 625) : (5000 - (k - 16) * 625));
}
static void fill_wave(int frame, int scenario) {
    int base = frame * 128;
    for (int i = 0; i < 128; i++) {
        s16 l = wave_at(base + i);
        s16 r = l;
        if (scenario == 1) r = (s16)(-l);
        else if (scenario == 2) r = wave_at(base + i - 4);
        else if (scenario == 3) r = 0;
        pcm[2 * i] = l;
        pcm[2 * i + 1] = r;
    }
    for (int i = 256; i < 1024; i++) pcm[i] = 0;
}
static s32 sum_abs(const s16 *p, int count) {
    s32 sum = 0;
    for (int i = 0; i < count; i++) {
        s32 v = p[i];
        sum += v < 0 ? -v : v;
    }
    return sum;
}

static void *setup_bf(u32 sr, u32 geom, u32 noise_mode, u32 noise_est, u32 gain_bits) {
    u32 size = IaaBf_GetBufferSize();
    if (size == 0 || size > sizeof(workbuf)) return 0;
    zero_work(size);
    u32 init_attr[4];
    init_attr[0] = 0x80u;
    init_attr[1] = sr;
    init_attr[2] = geom;
    init_attr[3] = 2u;
    void *h = IaaBf_Init(workbuf, init_attr);
    if (!h) return 0;
    u32 cfg[5];
    cfg[0] = 0;
    cfg[1] = 0;
    cfg[2] = noise_mode;
    cfg[3] = noise_est;
    cfg[4] = gain_bits;
    if (!IaaBf_Config(h, cfg)) return 0;
    return h;
}

static void run_probe(u32 sr, u32 geom, u32 noise_mode, u32 noise_est, u32 gain_bits) {
    void *h = setup_bf(sr, geom, noise_mode, noise_est, gain_bits);
    puts_raw("sr="); put_int((int)sr); puts_raw(" geom="); put_int((int)geom);
    puts_raw(" handle="); put_int((int)(unsigned long)h);
    if (!h) { puts_raw(" INITFAIL\n"); return; }
    fill_impulse_pcm();
    s32 before = sum_abs(pcm, 256);
    s32 angle = -0x8000;
    int rr = 0;
    for (int n = 0; n < 20; n++) {
        rr = IaaBf_Run(h, pcm, &angle);
        if (rr != 0) break;
    }
    s32 after = sum_abs(pcm, 256);
    puts_raw(" run="); put_int(rr);
    puts_raw(" before="); put_int((int)before);
    puts_raw(" after="); put_int((int)after);
    puts_raw(" out=");
    for (int i = 0; i < 8; i++) { put_int((int)pcm[i]); puts_raw(i == 7 ? "\n" : ","); }
    IaaBf_Free(h);
}

static void run_directivity(u32 sr, u32 geom) {
    const char *names[4] = {"inphase", "antiphase", "delay4", "leftonly"};
    puts_raw("directivity sr="); put_int((int)sr); puts_raw(" geom="); put_int((int)geom); puts_raw("\n");
    for (int sc = 0; sc < 4; sc++) {
        void *h = setup_bf(sr, geom, 0, 0, 0x3f000000u);
        if (!h) { puts_raw(names[sc]); puts_raw(" INITFAIL\n"); return; }
        s32 angle = -0x8000;
        int rr = 0;
        s32 last_sum = 0;
        for (int n = 0; n < 64; n++) {
            fill_wave(n, sc);
            rr = IaaBf_Run(h, pcm, &angle);
            if (rr != 0) break;
            if (n >= 56) last_sum += sum_abs(pcm, 128);
        }
        puts_raw(names[sc]); puts_raw(" run="); put_int(rr);
        puts_raw(" outsum="); put_int((int)last_sum);
        puts_raw(" out=");
        for (int i = 0; i < 4; i++) { put_int((int)pcm[i]); puts_raw(i == 3 ? "\n" : ","); }
        IaaBf_Free(h);
    }
}

int c_main(int argc, char **argv) {
    u32 sr = 16000, geom = 100, noise_mode = 0, noise_est = 0;
    u32 gain_bits = 0x3f000000u;
    if (argc > 1 && pref(argv[1], "sweep")) {
        u32 rates[3] = {8000u, 16000u, 48000u};
        u32 geoms[3] = {0u, 100u, 1000u};
        for (int i = 0; i < 3; i++) for (int j = 0; j < 3; j++) run_probe(rates[i], geoms[j], 0, 0, gain_bits);
        return 0;
    }
    if (argc > 1 && pref(argv[1], "dir")) {
        if (argc > 2) sr = (u32)to_int(argv[2]);
        if (argc > 3) geom = (u32)to_int(argv[3]);
        run_directivity(sr, geom);
        return 0;
    }
    if (argc > 1) sr = (u32)to_int(argv[1]);
    if (argc > 2) geom = (u32)to_int(argv[2]);
    if (argc > 3) noise_mode = (u32)to_int(argv[3]);
    if (argc > 4) noise_est = (u32)to_int(argv[4]);
    if (argc > 5) gain_bits = (u32)to_int(argv[5]);
    puts_raw("BF probe start\n");
    puts_raw("size="); put_int((int)IaaBf_GetBufferSize()); puts_raw("\n");
    run_probe(sr, geom, noise_mode, noise_est, gain_bits);
    puts_raw("done\n");
    return 0;
}
