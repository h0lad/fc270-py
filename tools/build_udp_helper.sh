#!/bin/sh
set -e
cd "$(dirname "$0")/.."
arm-linux-gnueabihf-gcc -nostdlib -static -Os \
  -fno-stack-protector -fno-builtin -fno-unwind-tables \
  -fno-asynchronous-unwind-tables -fno-pic \
  -Wl,-e,_start -Wl,--build-id=none \
  tools/ft270_udp_helper_start.S tools/ft270_udp_helper.c \
  -o src/ft270/data/ft270_udp_helper
arm-linux-gnueabihf-strip src/ft270/data/ft270_udp_helper || true
ls -l src/ft270/data/ft270_udp_helper
