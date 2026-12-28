; Core 0 owns GPIO 0 (REQ). The peer drives GPIO 1 (ACK), initially low.
; Drop REQ on either outcome. A timeout leaves a snapshot at PC 1.
PIN 0, HIGH
WAIT 1, HIGH, 16
PIN 0, LOW
HALT
