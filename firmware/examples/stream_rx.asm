; Core 1 of the simultaneous mailbox stress test. GPIO 1 is push-pull.
; Each pair fills the peer FIFO. Check both received words in order and
; keep the latest pair in RAM[0:2]. A mismatch stops the pulse train.
LDI R0, 0x27ae
LDI R1, 0xf831
LDI R2, 1024
LDI R4, 0
LDI R5, 1
PIN 1, LOW

; 20 instructions per pair. The response rises at request +8.
pair:
NOP
SEND R0, 0
ADDI R0, 257
SEND R0, 0
PIN 1, HIGH
RECV R3, 0
ST R3, R4
XOR R3, R1
JNZ R3, fail
PIN 1, LOW
ADDI R1, 257
RECV R3, 0
ST R3, R5
XOR R3, R1
JNZ R3, fail
ADDI R1, 257
ADDI R0, 257
ADDI R2, -1
NOP
JNZ R2, pair

; Withhold the next response. The host stops this pending wait and
; restarts at resume (PC 28) to drain the two retained words.
WAIT 7, HIGH, 65535
JTO fail
resume:
PIN 1, HIGH
LDI R4, 2
RECV R3, 0
ST R3, R4
ADDI R4, 1
RECV R3, 0
ST R3, R4
PIN 1, LOW
HALT
fail:
HALT
