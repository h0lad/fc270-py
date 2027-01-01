.syntax unified
.arm
.section .text.start, "ax", %progbits
.balign 4
.global _start
.type _start, %function
.hidden _start
_start:
    ldr r0, [sp]
    add r1, sp, #4
    bl ft270_main
    mov r7, #1
    svc #0
.size _start, . - _start
.section .note.GNU-stack, "", %progbits
