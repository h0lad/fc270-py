#!/bin/sh
set -eu

TOOLS_DIR=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)
. "$TOOLS_DIR/build_common.sh"

"$CC" $WARNING_FLAGS $COMMON_FLAGS -fno-pic -nostdlib $INCLUDE_FLAGS \
  -Wl,-e,_start -Wl,--build-id=none -Wl,-z,max-page-size=0x1000 -Wl,--gc-sections \
  -Wl,--dynamic-linker=/lib/ld-linux-armhf.so.3 -Wl,-rpath,/lib \
  "$SOURCE_DIR/arch/start.S" \
  "$SOURCE_DIR/syscall.c" \
  "$SOURCE_DIR/text.c" \
  "$SOURCE_DIR/console.c" \
  "$SOURCE_DIR/bf_probe.c" \
  "$SOURCE_DIR/bf_probe_main.c" \
  -L "$ROOTFS_DIR/lib" -l:libBF_LINUX.so -l:libgcc_s.so.1 \
  -o /tmp/bf_probe

"$STRIP" /tmp/bf_probe || true
ls -l /tmp/bf_probe
arm-linux-gnueabihf-readelf -d /tmp/bf_probe | grep -E 'NEEDED|RPATH|RUNPATH'
arm-linux-gnueabihf-readelf --version-info /tmp/bf_probe | head -30
