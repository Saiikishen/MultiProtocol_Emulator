; Core 1. Keep a separate record while core 0 acknowledges its first failure.
PIN 1, HIGH
WAIT 6, HIGH, 2     ; PC 1: timeout before the host releases GPIO 7
WAIT 7, HIGH, 65535
JTO stop
SLEEP 8
RECV R0, 0          ; PC 5: the FIFO is full just before this edge
RECV R1, 0
LDI R2, 0
ST R0, R2
ADDI R2, 1
ST R1, R2
PIN 1, LOW
stop:
HALT
