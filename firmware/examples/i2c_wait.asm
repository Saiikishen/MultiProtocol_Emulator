; SCL low/release/bounded-wait primitive, NOT a complete I2C controller.
; Harness owns pin0 as open-drain and supplies resolved/synchronized SCL.
PIN 0, LOW
SLEEP 4
PIN 0, Z
WAIT 0, HIGH, 8    ; arms cycle11, deadline19, event-on-deadline wins
JTO failed
LDI R0, 1
HALT
failed:
LDI R0, 0xffff
HALT
