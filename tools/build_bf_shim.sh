#!/bin/sh
set -eu

TOOLS_DIR=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)
. "$TOOLS_DIR/build_common.sh"

"$CC" $WARNING_FLAGS $COMMON_FLAGS -fPIC -nostdlib -shared \
  $INCLUDE_FLAGS -Wl,--build-id=none -Wl,-z,max-page-size=0x1000 -Wl,-z,relro -Wl,-z,now \
  -Wl,--gc-sections \
  "$SOURCE_DIR/syscall.c" \
  "$SOURCE_DIR/text.c" \
  "$SOURCE_DIR/console.c" \
  "$SOURCE_DIR/log.c" \
  "$SOURCE_DIR/audio_queue.c" \
  "$SOURCE_DIR/bf_runtime.c" \
  "$SOURCE_DIR/vhd_patch.c" \
  "$SOURCE_DIR/bf_shim_main.c" \
  -L "$ROOTFS_DIR/lib" -l:libBF_LINUX.so -l:libSSL_LINUX.so -l:libdl.so.2 -l:libgcc_s.so.1 \
  -o /tmp/bf_shim.so

"$STRIP" /tmp/bf_shim.so || true
ls -l /tmp/bf_shim.so
arm-linux-gnueabihf-readelf -d /tmp/bf_shim.so | grep -E 'NEEDED|SONAME|BIND_NOW'
arm-linux-gnueabihf-readelf --version-info /tmp/bf_shim.so | head -30
