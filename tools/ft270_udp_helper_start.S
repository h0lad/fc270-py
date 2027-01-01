.syntax unified
.arm
.global _start
_start:
    ldr r0, [sp]
    add r1, sp, #4
    bl c_main
    mov r7, #1
    svc #0
