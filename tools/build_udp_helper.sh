#!/bin/sh
set -eu

TOOLS_DIR=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)
. "$TOOLS_DIR/build_common.sh"

"$CC" $WARNING_FLAGS $COMMON_FLAGS -fno-pic -static -nostdlib \
  $INCLUDE_FLAGS -Wl,-e,_start -Wl,--build-id=none -Wl,--gc-sections \
  "$SOURCE_DIR/arch/start.S" \
  "$SOURCE_DIR/syscall.c" \
  "$SOURCE_DIR/text.c" \
  "$SOURCE_DIR/console.c" \
  "$SOURCE_DIR/udp.c" \
  "$SOURCE_DIR/udp_main.c" \
  -o "$PROJECT_DIR/src/ft270/data/ft270_udp_helper"

"$STRIP" "$PROJECT_DIR/src/ft270/data/ft270_udp_helper" || true
ls -l "$PROJECT_DIR/src/ft270/data/ft270_udp_helper"
