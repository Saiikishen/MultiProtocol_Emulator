; One UART 8N1 frame, byte 0xA5, pin 0, 16 model ticks/bit.
; Harness configures ownership bit0; no ASIC clock or baud is claimed.
LDI R0, 0x00A5
LDI R1, 1
LDI R2, 0
PIN 0, HIGH
SLEEP 14
OUT R2             ; start bit at cycle25
SLEEP 12
OUT R0             ; data bit0 at cycle41
SHR R0, 1
SLEEP 10
OUT R0             ; data bit1
SHR R0, 1
SLEEP 10
OUT R0             ; data bit2
SHR R0, 1
SLEEP 10
OUT R0             ; data bit3
SHR R0, 1
SLEEP 10
OUT R0             ; data bit4
SHR R0, 1
SLEEP 10
OUT R0             ; data bit5
SHR R0, 1
SLEEP 10
OUT R0             ; data bit6
SHR R0, 1
SLEEP 10
OUT R0             ; data bit7
SLEEP 12
PIN 0, HIGH        ; stop bit at cycle169
SLEEP 14
HALT
