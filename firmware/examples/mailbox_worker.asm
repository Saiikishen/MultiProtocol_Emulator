; Core 0. Reply to the peer's pin sample, then leave a completion token.
; GPIO 0 is a push-pull activity indicator. The host stops the program.
PIN 0, HIGH
RECV R2, 16
JTO idle
XORI R2, 0xbeef
SEND R2, 0
LDI R3, 0xd00e
SEND R3, 0
idle: JMP idle
