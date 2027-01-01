#!/bin/sh
set -eu

TOOLS_DIR=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)
PROJECT_DIR=$(CDPATH= cd -- "$TOOLS_DIR/.." && pwd)
ROOTFS_DIR=$PROJECT_DIR/../firmware/fc270-4k-jx1702us/rootfs_mtd8_extracted
SOURCE_DIR=$TOOLS_DIR/c/src
INCLUDE_FLAGS="-I$TOOLS_DIR/c/include"

CC=${CC:-arm-linux-gnueabihf-gcc}
STRIP=${STRIP:-arm-linux-gnueabihf-strip}

WARNING_FLAGS="-std=c23 -Wall -Wextra -Werror -Wpedantic -Wshadow -Wstrict-prototypes -Wmissing-prototypes"
COMMON_FLAGS="-Os -flto -ffreestanding -fno-builtin -fno-stack-protector -fno-unwind-tables -fno-asynchronous-unwind-tables -ffunction-sections -fdata-sections"
