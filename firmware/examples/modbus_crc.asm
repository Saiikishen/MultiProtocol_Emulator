; Modbus CRC kernel, NOT an RTU server or frame parser.
; Host model initializes data[0]=byte count, data[1..count]=bytes.
; For this fixture use <=254 bytes; result is R0 and data[255].
LDI R0, 0xffff
LDI R1, 0
LD R2, R1
ADDI R1, 1
JZ R2, done
byte_loop:
LD R3, R1
ANDI R3, 0xff
XOR R0, R3
LDI R4, 8
bit_loop:
MOV R5, R0
ANDI R5, 1
SHR R0, 1
JZ R5, even_bit
XORI R0, 0xa001
even_bit:
ADDI R4, -1
JNZ R4, bit_loop
ADDI R1, 1
ADDI R2, -1
JNZ R2, byte_loop
done:
LDI R6, 255
ST R0, R6
HALT
