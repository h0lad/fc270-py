#!/bin/sh
set -e
cd "$(dirname "$0")/.."
ROOT="../firmware/fc270-4k-jx1702us/rootfs_mtd8_extracted"
arm-linux-gnueabihf-gcc -nostdlib -shared -fPIC -Os \
  -fno-stack-protector -fno-builtin -fno-unwind-tables -fno-asynchronous-unwind-tables \
  -Wl,--build-id=none -Wl,-z,max-page-size=0x1000 -Wl,-z,relro -Wl,-z,now \
  tools/bf_shim.c \
  -L "$ROOT/lib" -l:libBF_LINUX.so -l:libSSL_LINUX.so -l:libdl.so.2 -l:libgcc_s.so.1 \
  -o /tmp/bf_shim.so
arm-linux-gnueabihf-strip /tmp/bf_shim.so || true
ls -l /tmp/bf_shim.so
arm-linux-gnueabihf-readelf -d /tmp/bf_shim.so | grep -E 'NEEDED|SONAME|BIND_NOW'
arm-linux-gnueabihf-readelf --version-info /tmp/bf_shim.so | head -30
