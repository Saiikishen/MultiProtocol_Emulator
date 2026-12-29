# Serial host controller

Updated 26 December 2026. `src/mpe_host_controller.v` implements all 21 commands from
the [host byte contract](host-interface.md), with the fixed Day 5 geometry of
256 instruction words and 256 data words per core. It connects the
[SPI link](spi-link.md) to `mpe_dual_core` and the [monitor](monitor-integration.md).
All three blocks use the system clock. The link finishes collecting a CS
window before handing its request to the controller. No serial shift
register can directly write SRAM.

## Packet validation and command effects

The request interface carries a pulse, up to 43 packed bytes, the count of
complete bytes and a partial/overflow flag. Byte zero occupies bits 7:0.
On `request_valid`, the controller captures the length, frame error and
sequence number. It reads the packet directly from the link's register.
Any standalone producer must hold `request_bytes` stable from that pulse
through response retrieval, unless reset aborts the command. The controller
becomes busy and performs these checks in order.

1. Complete framing, magic, version, maximum payload and exact total length.
2. Request CRC, one byte per system clock.
3. Recognized command, core selection, reserved fields, count, range and state.
4. The complete upload chunk's order and range before issuing its first write.

The rejection order follows `emulator/host.py`. For example, unknown commands
return BAD_COMMAND before target validation, while per-core memory writes reject a
running target before inspecting their remaining fields. START_BOTH checks
core 0 and then core 1 before issuing one simultaneous-start control pulse.
Frame errors use the sequence byte if three complete bytes arrived, otherwise
`0xff`. Malformed packets do not issue core or memory requests.

Requests are serialized internally. Every control or memory request is a
single-cycle pulse followed by acknowledgment handling. Control and SRAM
requests are never asserted together. The private memory port remains with a
running core; host data access and image programming require a stopped target.
The other core continues executing during packet checks, data movement, CRC
calculation and response reads.

The global MAILBOX_STATUS command samples both direction counts on a single
dispatch edge. The response remains frozen through retries. CLEAR_MAILBOXES
checks the global target and empty fields before checking both running flags.
The controller then issues control code 7 with target 3 and value zero.
The dual-core block checks the stopped condition again and acknowledges the
clear. An unexpected error or missing acknowledgment returns INTERNAL_ERROR.
See [the wire formats](host-interface.md) for commands 0x50 and 0x51.

## Monitor control and capture

The [monitor commands](host-interface.md#timing-monitor-commands) use
target `ff` and bypass the SRAM and core request ports. CONFIG_MONITOR
validates the entire 12-byte payload before committing the 92 setting
bits. A nonzero enable mask means configured. ARM_MONITOR changes the
armed flag at dispatch. The detector sees the new flag on the next
sampling edge. Disarming cancels open measurements and preserves the
first violation.

READ_MONITOR copies the record and live flags at dispatch. A hit on
that edge is visible to a subsequent read. ACK_MONITOR issues a one-cycle
pulse that the record consumes on the next edge, before READY. A new hit
on that edge wins. Retrying a response fetch cannot repeat the ACK.
The [serial tests](../test/host/monitor_checks.vh) exercise invalid settings,
interrupted reads, simultaneous ACK and capture, and independent clearing
of the three records.

## Complete-image validation

The controller maintains separate expected length, accepted-word cursor and
rolling image CRC for each core. BEGIN acknowledges the core's image invalidation
before initializing this tracking state. WRITE_PROGRAM requires 1..8 words,
exact payload length, contiguous order and a complete range inside the declared
image. Its rolling CRC is calculated from the frozen payload, then every word
is written and acknowledged. Cursor/CRC publication and the successful response
occur only after the last acknowledgment.

COMMIT requires accepted length equal to expected length and the host-provided
CRC equal to the rolling CRC. Only then does the controller issue the Day 5
trusted COMMIT operation. Partial images, holes, duplicate chunks, incorrect
CRCs and writes outside the declared image therefore cannot make an image
startable through the serial interface. BEGIN replaces the stopped core's
previous image immediately; this design has no second image bank or rollback.
Raw instruction encodings are permitted in a valid image and are checked by
the core during execution.

WRITE_DATA validates its whole 1..16-word span before any write. READ_DATA clears
the response register, then stores the low 16 bits of each acknowledged word
in its final payload slot. The last word is registered before READ_FINISH.
READY stays low until the header and CRC are complete. An error replaces
the partial read with a zero-length error response and clears padding.
No data-validity bitmap is added: software must initialize words before reading
them. The model-only UNINITIALIZED_DATA diagnostic is not a hardware promise;
unknown SRAM data propagates as unknown bits in four-state simulation.

## Coherent responses and processing time

STATUS, READ_SNAPSHOT and READ_SNAPSHOT_EXT copy their fields on one dispatch edge. Timestamp,
PC, pin levels and other fields are not reread while the response is transmitted.
PROGRAM_STATUS similarly captures the upload cursor/CRC together. Response CRC
is calculated one byte per edge, then `response_valid` is asserted. All 39 packed
response bytes, including zero padding, remain immutable until the SPI link
reports an exactly complete fetch. Short, long and partial fetches replay the
same result without repeating the command.

READ_SNAPSHOT_EXT reads the selected core's saved four-bit count pair.
The controller zero-extends each count to a byte in sender order. The legacy
command retains its 12-byte payload and CRC position. A snapshot read that
coincides with capture sees the previous record because both the controller
and the core sample their inputs on the same clock edge.

`request_busy` remains high during processing and while a response is pending.
A link window that starts while processing is ignored even if READY rises before
that window ends. The host waits for READY before starting its response fetch;
it must not use a fixed software delay in place of the handshake. The host
contract's byte model does not represent this nonzero hardware processing time.

CRC polynomial, initialization, byte order, payload layouts and ordinary status
codes match the host contract. Snapshot cause 7, MEMORY_RESPONSE, is passed
through from the Day 5 hardware diagnostic. A request needs at most 41 request
CRC edges, 32 rolling-image CRC edges, 16 acknowledged memory transfers and
37 response CRC edges, depending on its command. These are implementation work
counts, not a supported SPI or ASIC clock frequency.

## Reset and unexpected downstream failures

Reset cancels controller requests, invalidates pending responses and clears all
upload tracking, monitor configuration and arming. The enclosing system
resets both cores and all three records at the same time. SRAM
contents are not erased; configure, upload and initialize again after reset.

The included adapters have fixed response latency. Each bus operation nevertheless
has a 16-wait-edge timeout. An error response or missing acknowledgment produces
INTERNAL_ERROR (status 16), avoiding indefinite busy. Upload failures additionally
invalidate controller-side upload tracking, so another WRITE/COMMIT requires a
new BEGIN. Status 16 is an integration failure, not an ordinary malformed-host
request result; reset and reload before continuing.

No rollback of already acknowledged SRAM writes is claimed for an unexpected
downstream fault. Ordinary malformed frames/chunks are rejected before any write;
an internal bus failure is a different failure class. A late or corrupt response
after this timeout lies outside the fixed-latency adapter contract.

## Verification boundary

The Day 6 serial tests exercise this controller through SPI pins and actual IHP
functional SRAM models, with independent packet CRC/response checks and software
oracle fixtures. Read [Day 6](../daily_updates/Day6.md) for measured results and reproduction.
Simulation does not prove metastability performance, physical clock margins,
SRAM power connectivity or placement/routing. The [Tiny Tapeout wrapper](../src/project.v)
now exposes the serial link through the [implemented pin map](pin-map.md).
The [Day 11 wrapper test](../test/README.md) uploads two programs over SPI,
checks the live FIFO counts and reads back the sample and reply from SRAM.
[Day 11](../daily_updates/Day11.md) records the local functional checks and physical limits.

The [Day 21 stream](../test/README.md#stress-the-mailboxes-during-host-traffic)
checks both STATUS responses, queue order and peer restart under load.
The [rollover bench](../test/host/README.md#deadlines-across-timestamp-wrap)
seeds the simulation timestamp close to wrap and reads a frozen STATUS
reply while both cores and the monitor reach a shared deadline.
