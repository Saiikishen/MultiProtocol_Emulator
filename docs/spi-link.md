# SPI transport RTL contract

Updated 19 December 2026. `src/mpe_spi_link.v` implements the serial transport for the
[host command protocol](host-interface.md). It receives complete CS-framed
requests and fetches frozen responses. The separate host controller checks
packet fields and CRC and executes commands; the transport never writes SRAM
or starts a core directly.

## Serial timing and synchronization

The interface is SPI mode 0, MSB first within each byte. CS, SCK and MOSI each
pass through two synchronizer registers. Edge detection and all transport
state run on `clk`; external SCK is not used as an RTL clock. MISO changes after
a synchronized falling SCK edge and is sampled externally on a rising edge.
Its first byte is always zero, so the first mode-0 bit does not depend on a
previous falling edge. Raw CS deassertion and reset gate MISO to zero.

The conservative functional contract requires:

- Every SCK high and low interval lasts at least **eight system-clock periods**.
- CS is low for at least eight periods before the first rising SCK edge and
  remains low for at least eight periods after the final falling SCK edge.
- CS is high for at least eight periods between windows; SCK idles low.
- MOSI is set on or before the preceding falling edge, remains stable through
  the rising edge, and is held until the next falling edge. The first bit is
  stable before the first rising edge by at least eight periods.
- After submitting a request, wait for READY before fetching its response.
  Do not send another command until an exact response fetch has completed.

These are digital functional-test assumptions, not a characterized pad timing
specification or guaranteed silicon SPI rate. Two-flop synchronizers reduce
metastability risk but do not prove its probability or preserve arbitrarily
short pulses. The [reset and asynchronous input review](reset-and-cdc.md)
records the phase tests, synchronizer placement, routed timing and remaining
limits on external timing.

## Request boundary

At synchronized CS assertion the link first checks whether the prior
`request_valid` or `response_take` pulse is being consumed on this edge.
If so, it ignores the whole new window. This guards against an unusually
short CS gap without changing the eight-clock minimum. Otherwise it selects
a fetch if `response_valid` is high, ignores traffic if the controller is
busy, or starts a request when idle. That decision cannot change midway
through a window. A response becoming available while an ignored window is in
progress is neither exposed nor consumed.

A request buffers at most 43 bytes in `request_bytes`, with byte zero in bits
7:0. `request_length[5:0]` counts complete bytes and saturates at 44. A nonzero
first byte causes a one-clock `request_valid` pulse only after CS rises. Empty
windows and partial first bytes also produce a malformed request. `request_bad`
is set for an empty window, any incomplete final byte or more than 43 bytes.
The controller must reject that flag before applying command effects.

A completed first MOSI byte of zero while no response is pending is an idle
poll: MISO stays zero and the window creates no request, including any later
dummy bits. A nonzero packet's wrong magic, lengths or CRC are controller
errors rather than transport commands. The transport stores no more than the
first 43 bytes even if the host clocks indefinitely; the saturating count
prevents a long frame from wrapping into a valid short one.

The link holds `request_bytes` stable from `request_valid` through the edge
that consumes `response_take`, unless reset aborts the command. The controller
reads this register directly throughout validation and execution. Only a new
idle request window may overwrite it. There is no second request queue.

## Frozen response and replay

The controller owns `response_valid` and `response_bytes[311:0]`. It can stage
read data in that register while `response_valid` is low. Once valid, the buffer
contains the complete encoded response, padded with zeros to 39 bytes, with
byte zero in bits 7:0. It must remain immutable until `response_take` or reset.

When a response was pending at CS assertion, the first received MOSI byte must
be zero. MISO returns one zero byte followed by the 39 response bytes. A nonzero
first MOSI byte causes the entire window to return zeros without accepting a
command. Bytes beyond the 40-byte fetch are also zero.

Only a zero-marker window with **exactly 40 complete bytes and no partial final
byte** pulses `response_take` at CS deassertion. A short, long, partial or empty
fetch retains the response. A later valid fetch restarts at byte zero without
re-executing its command. The counter saturates rather than wrapping, so even
very long windows cannot accidentally consume the response.

Reset flushes partial receive state and pending transport pulses. The enclosing
system must also reset the host controller so an old response cannot survive
as an unintended new transaction. MISO is an output-only zero-idle signal;
sharing a conventional MISO bus requires external gating.
