; Count set bits in a byte buffer in the core's private SRAM.
; Data word 0 holds the length (0..254). Words 1..length hold one byte each.
; Return the total in R0 and word 255. No GPIO or mailbox activity.
LDI R0, 0
LDI R1, 0
LD R2, R1
JZ R2, done
next_byte:
ADDI R1, 1
LD R3, R1
LDI R4, 8
next_bit:
MOV R5, R3
ANDI R5, 1
ADD R0, R5
SHR R3, 1
ADDI R4, -1
JNZ R4, next_bit
ADDI R2, -1
JNZ R2, next_byte
done:
LDI R6, 255
ST R0, R6
HALT
