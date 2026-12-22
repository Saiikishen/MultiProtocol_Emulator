; Run on core 1 after the worker has left a single completion token.
; Core 0 stays in its idle loop. Both sends below fit in the empty 1->0 FIFO.
SEND R0, 0
SEND R0, 0
; The third send times out at PC 2 with counts [1, 2] in sender order.
SEND R0, 0
; Consume the token. Live counts now read [0, 2], the record stays [1, 2].
RECV R1, 0
HALT
