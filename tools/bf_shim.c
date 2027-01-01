/* LD_PRELOAD shim for vhd_app: runs libBF beamforming on MI_AI_GetFrame audio.
 * Uses direct syscalls for logging and links only against camera libs.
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
static long sys_open(const char *p, int flags, int mode) { return sc6(5, (long)p, flags, mode, 0, 0, 0); }
static long sys_read(int fd, void *buf, long len) { return sc6(3, (long)fd, (long)buf, len, 0, 0, 0); }
static long sys_write(int fd, const void *buf, long len) { return sc6(4, (long)fd, (long)buf, len, 0, 0, 0); }
static long sys_close(int fd) { return sc6(6, fd, 0, 0, 0, 0, 0); }
static long sys_mprotect(void *addr, long len, int prot) { return sc6(125, (long)addr, len, prot, 0, 0, 0); }
static long sys_cacheflush(void *start, void *end) { return sc6(0x0f0002, (long)start, (long)end, 0, 0, 0, 0); }

static int slen(const char *s) { int n = 0; while (s[n]) n++; return n; }
static void log_fd(int fd, const char *s) { sys_write(fd, s, slen(s)); }
static void log_int(int fd, int v) {
    char b[16]; int i = 0; unsigned int u;
    if (v < 0) { sys_write(fd, "-", 1); u = (unsigned int)(-v); } else u = (unsigned int)v;
    if (!u) { sys_write(fd, "0", 1); return; }
    while (u > 0) { b[i++] = (char)('0' + (u % 10)); u /= 10; }
    while (i--) sys_write(fd, &b[i], 1);
}
static void log_line(const char *s, int value) {
    long fd = sys_open("/tmp/bf_shim.log", 0x441, 0644);
    if (fd < 0) return;
    log_fd((int)fd, s); log_fd((int)fd, "="); log_int((int)fd, value); log_fd((int)fd, "\n");
    sys_close((int)fd);
}

extern void *dlsym(void *handle, const char *symbol);
#define RTLD_NEXT ((void *)-1)
typedef int (*getframe_fn)(int, unsigned int, void *, void *, int);

extern u32 IaaBf_GetBufferSize(void);
extern void *IaaBf_Init(void *workbuf, const void *init_attr);
extern int IaaBf_Config(void *handle, const void *cfg_attr);
extern int IaaBf_Run(void *handle, s16 *pcm, s32 *angle);
extern int IaaBf_Free(void *handle);
extern int IaaSsl_GetBufferSize(void);
extern void *IaaSsl_Init(void *workbuf, const void *init_attr);
extern void *IaaSsl_Config(void *handle, const void *cfg_attr);
extern int IaaSsl_Run(void *handle, s16 *pcm);
extern int IaaSsl_Get_Direction(void *handle);

static getframe_fn real_getframe;
static void *bf_handle;
static u8 bf_work[0x50000u] __attribute__((aligned(16)));
static s16 inbuf[4096 * 2];
static s16 outbuf[4096 * 2];
static int in_frames;
static int out_frames;
static u32 sample_rate = 48000;
static u32 geometry = 100;
static int bf_calls;
static int frame_calls;
static int init_failed;
static u8 ssl_work[0x50000u] __attribute__((aligned(16)));
static void *ssl_handle;
static int ssl_init_failed;
static int ssl_calls;

static void patch_vhd_app(void) {
    u8 ret0[4] = {0x00, 0x20, 0x70, 0x47};
    u32 addrs[2] = {0x6a566u, 0x4a474u};
    for (int n = 0; n < 2; n++) {
        u32 page = addrs[n] & ~0xfffu;
        long r = sys_mprotect((void *)page, 8192, 7);
        log_line(r == 0 ? "mprotect_ok" : "mprotect_err", (int)r);
        u8 *dst = (u8 *)addrs[n];
        for (int i = 0; i < 4; i++) dst[i] = ret0[i];
        sys_cacheflush((void *)addrs[n], (void *)(addrs[n] + 4));
    }
    log_line("patched_vhd_app", 1);
}

static int is_vhd_app(void) {
    char buf[128];
    long fd = sys_open("/proc/self/cmdline", 0, 0);
    if (fd < 0) return 0;
    long n = sys_read((int)fd, buf, 127);
    sys_close((int)fd);
    if (n <= 0) return 0;
    buf[n] = 0;
    for (int i = 0; i + 7 <= n; i++) {
        if (buf[i] == 'v' && buf[i+1] == 'h' && buf[i+2] == 'd' && buf[i+3] == '_' && buf[i+4] == 'a' && buf[i+5] == 'p' && buf[i+6] == 'p') return 1;
    }
    return 0;
}

__attribute__((constructor)) static void shim_ctor(void) {
    if (is_vhd_app()) patch_vhd_app();
}

static void init_bf(void) {
    if (bf_handle || init_failed) return;
    u32 size = IaaBf_GetBufferSize();
    if (size == 0 || size > sizeof(bf_work)) {
        init_failed = 1; log_line("bf_size_error", (int)size); return;
    }
    for (u32 i = 0; i < size; i++) bf_work[i] = 0;
    u32 attr[4];
    attr[0] = 128;
    attr[1] = sample_rate;
    attr[2] = geometry;
    attr[3] = 2;
    void *h = IaaBf_Init(bf_work, attr);
    if (!h) { init_failed = 1; log_line("bf_init_failed", 0); return; }
    u32 cfg[5];
    cfg[0] = 0; cfg[1] = 0; cfg[2] = 0; cfg[3] = 0; cfg[4] = 0x3f000000u;
    if (!IaaBf_Config(h, cfg)) { init_failed = 1; log_line("bf_config_failed", 0); return; }
    bf_handle = h;
    log_line("bf_init_ok_sr", (int)sample_rate);
    if (!ssl_handle && !ssl_init_failed) {
        int ssize = IaaSsl_GetBufferSize();
        log_line("ssl_size", ssize);
        if (ssize > 0 && ssize <= (int)sizeof(ssl_work)) {
            for (int i = 0; i < ssize; i++) ssl_work[i] = 0;
            u32 sa[4];
            sa[0] = 128;
            sa[1] = sample_rate;
            sa[2] = 100;
            sa[3] = 0;
            void *sh = IaaSsl_Init(ssl_work, sa);
            if (sh) {
                u32 sc[3];
                sc[0] = 25;
                sc[1] = (u32)-40;
                sc[2] = 0;
                if (IaaSsl_Config(sh, sc)) { ssl_handle = sh; log_line("ssl_init_ok", (int)sample_rate); }
                else { ssl_init_failed = 1; log_line("ssl_config_failed", 0); }
            } else { ssl_init_failed = 1; log_line("ssl_init_failed", 0); }
        } else { ssl_init_failed = 1; log_line("ssl_size_error", ssize); }
    }
}

static void shift_in(int frames) {
    int total = in_frames - frames;
    if (total < 0) total = 0;
    for (int i = 0; i < total * 2; i++) inbuf[i] = inbuf[i + frames * 2];
    in_frames = total;
}
static void shift_out(int frames) {
    int total = out_frames - frames;
    if (total < 0) total = 0;
    for (int i = 0; i < total * 2; i++) outbuf[i] = outbuf[i + frames * 2];
    out_frames = total;
}

static void process_frame(s16 *buf, u32 bytes) {
    if (bytes < 512 || bytes > 16384 || (bytes & 3) != 0) {
        log_line("skip_bytes", (int)bytes);
        return;
    }
    int frames = (int)(bytes / 4);
    if (frames <= 0) return;
    u32 inferred = (u32)frames * 100u;
    if (inferred >= 8000u && inferred <= 48000u) sample_rate = inferred;
    init_bf();
    if (!bf_handle) return;
    if (in_frames + frames > 4096) {
        log_line("in_overflow", in_frames + frames);
        in_frames = 0;
    }
    for (int i = 0; i < frames * 2; i++) inbuf[in_frames * 2 + i] = buf[i];
    in_frames += frames;
    while (in_frames >= 128) {
        s16 pcm[256];
        for (int i = 0; i < 256; i++) pcm[i] = inbuf[i];
        if (ssl_handle) {
            s16 ssl_pcm[256];
            for (int i = 0; i < 256; i++) ssl_pcm[i] = pcm[i];
            IaaSsl_Run(ssl_handle, ssl_pcm);
            ssl_calls++;
            if ((ssl_calls % 1000) == 1) {
                int dir = IaaSsl_Get_Direction(ssl_handle);
                log_line("ssl_dir", dir);
            }
        }
        s32 angle = -0x8000;
        int rr = IaaBf_Run(bf_handle, pcm, &angle);
        bf_calls++;
        if (rr != 0) {
            log_line("bf_run_failed", rr);
            shift_in(128);
            continue;
        }
        if (out_frames + 128 > 4096) {
            log_line("out_overflow", out_frames + 128);
            out_frames = 0;
        }
        for (int i = 0; i < 128; i++) {
            s16 mono = pcm[i];
            outbuf[(out_frames + i) * 2] = mono;
            outbuf[(out_frames + i) * 2 + 1] = mono;
        }
        out_frames += 128;
        shift_in(128);
    }
    if (out_frames >= frames) {
        for (int i = 0; i < frames * 2; i++) buf[i] = outbuf[i];
        shift_out(frames);
    } else {
        int avail = out_frames;
        for (int i = 0; i < avail * 2; i++) buf[i] = outbuf[i];
        for (int i = avail * 2; i < frames * 2; i++) buf[i] = 0;
        out_frames = 0;
    }
}

int MI_AI_GetFrame(int dev, unsigned int chn, void *frame, void *a4, int timeout) {
    if (!real_getframe) {
        real_getframe = (getframe_fn)dlsym(RTLD_NEXT, "MI_AI_GetFrame");
        log_line("dlsym_real", real_getframe ? 1 : 0);
    }
    if (!real_getframe) return -1;
    int ret = real_getframe(dev, chn, frame, a4, timeout);
    if (ret == 0 && frame) {
        frame_calls++;
        unsigned int bytes = *(u32 *)((u8 *)frame + 0x54);
        s16 *buf = *(s16 **)((u8 *)frame + 0x08);
        if (frame_calls <= 4) {
            log_line("frame_bytes", (int)bytes);
            log_line("frame_ptr_nonzero", buf ? 1 : 0);
        }
        if (buf && bytes >= 512) process_frame(buf, bytes);
        if (frame_calls == 50 || frame_calls == 500 || frame_calls == 5000) {
            log_line("frame_calls", frame_calls);
            log_line("bf_calls", bf_calls);
            log_line("out_frames", out_frames);
        }
    }
    return ret;
}
