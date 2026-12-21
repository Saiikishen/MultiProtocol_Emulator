; Core 1. GPIO 7 is open drain. R1 is zero after COMMIT.
; Store the pin sample in word 0 and the worker's reply in word 1.
PIN 7, LOW
IN R0
ST R0, R1
SEND R0, 0
RECV R2, 16
LDI R1, 1
ST R2, R1
idle: JMP idle
