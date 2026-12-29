; Core 0 of the simultaneous mailbox stress test. GPIO 0 is push-pull.
; Each pair fills the peer FIFO. Check both received words in order and
; keep the latest pair in RAM[0:2]. A mismatch stops the pulse train.
LDI R0, 0xf831
LDI R1, 0x27ae
LDI R2, 1024
LDI R4, 0
LDI R5, 1
PIN 0, LOW

; 20 instructions per pair. The response rises at request +8.
pair:
PIN 0, HIGH
SEND R0, 0
ADDI R0, 257
SEND R0, 0
PIN 0, LOW
RECV R3, 0
ST R3, R4
XOR R3, R1
JNZ R3, fail
NOP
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

; Leave a final pair queued. Maintain the same eight-high, 32-low
; waveform through the host stopping and restarting the receiver.
PIN 0, HIGH
SEND R0, 0
ADDI R0, 257
SEND R0, 0
PIN 0, LOW
SLEEP 28
pulse:
PIN 0, HIGH
SLEEP 4
PIN 0, LOW
SLEEP 26
JMP pulse
fail:
HALT
