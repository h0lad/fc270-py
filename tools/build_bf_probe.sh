#!/bin/sh
set -e
cd "$(dirname "$0")/.."
ROOT="../firmware/fc270-4k-jx1702us/rootfs_mtd8_extracted"
arm-linux-gnueabihf-gcc -nostdlib -Os \
  -fno-stack-protector -fno-builtin -fno-pic \
  -fno-unwind-tables -fno-asynchronous-unwind-tables \
  -Wl,-e,_start -Wl,--build-id=none -Wl,-z,max-page-size=0x1000 \
  -Wl,--dynamic-linker=/lib/ld-linux-armhf.so.3 \
  -Wl,-rpath,/lib \
  tools/bf_probe_start.S tools/bf_probe.c \
  -L "$ROOT/lib" -l:libBF_LINUX.so -l:libgcc_s.so.1 \
  -o /tmp/bf_probe
arm-linux-gnueabihf-strip /tmp/bf_probe || true
ls -l /tmp/bf_probe
arm-linux-gnueabihf-readelf -d /tmp/bf_probe | grep -E 'NEEDED|RPATH|RUNPATH'
arm-linux-gnueabihf-readelf --version-info /tmp/bf_probe | head -30
