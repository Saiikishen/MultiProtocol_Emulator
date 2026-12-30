; Core 0. Start both cores with empty mailboxes, GPIO 6 and 7 low.
; The host pauses a snapshot read while GPIO 7 is low.
PIN 0, HIGH
RECV R0, 0          ; PC 1: first failure, empty inbox
WAIT 6, HIGH, 0     ; PC 2: later timeout must leave the first failure intact
WAIT 7, HIGH, 65535
JTO stop            ; retain the original record if the host misses the window
ACK
LDI R0, 0x1234
SEND R0, 0
ADDI R0, 1
SEND R0, 0
SEND R0, 0          ; PC 10: full on the edge where core 1 removes the first word
PIN 0, LOW
stop:
HALT
