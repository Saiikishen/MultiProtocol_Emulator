# Host interface v0.1: command and transaction model

For the working Linux client, see [load and reload programs over SPI](host-driver.md).
The [driver](../tools/spi_host.py) uses the packet codec below and exchanges
requests through GPIO. The [wrapper test](../test/host_driver.py) runs the same
driver against the chip pins in simulation.

28 November 2026. `emulator/host.py` defines a provisional binary command
contract and a byte-transaction oracle around the Day 2 machine. It does not
implement SPI pins, clock-domain crossings or SRAM RTL. The wrapper's electrical
interface is SPI mode 0, MSB first within each byte, with active-low CS and a
separate READY output. Multi-byte numbers inside packets are little-endian.
See the [pin map](pin-map.md).

Update, 12 December: [Day 6](../daily_updates/Day6.md) implements this serial command path in
`mpe_spi_link`, `mpe_host_controller` and `mpe_system`. The byte model remains a
transaction-level oracle; it does not model wire or internal processing time.
See the [controller contract](host-rtl.md) and [serial timing contract](spi-link.md)
for RTL acceptance, synchronization and reset details. The [Day 7](../daily_updates/Day7.md)
fabrication wrapper connects the SPI link to the Tiny Tapeout pins. A local
[wrapper test](../test/README.md) verifies loading and readback over those pins.

[Day 11](../daily_updates/Day11.md) adds two global mailbox commands and two snapshot
causes. Version 1 framing, INFO and all earlier response layouts are unchanged.

[Day 12](../daily_updates/Day12.md) adds an extended snapshot read. The new
command returns both FIFO counts from the original failure edge. Existing
hosts can keep using the 12-byte read with the same version 1 framing.

Day 18 adds [four global monitor commands](#timing-monitor-commands).
The framing, INFO response and per-core records stay unchanged. Older
endpoints return BAD_COMMAND for these four codes.

## Request, response and recovery

One request occupies one CS window while READY is low and no command is already
outstanding. After submitting it, wait for READY before fetching the response;
READY low during processing is not permission to submit a second command:

| Byte offset | Request field |
| --- | --- |
| 0 | Magic `0xa5` |
| 1 | Version `0x01` |
| 2 | Sequence, 0..255 |
| 3 | Command |
| 4 | Core 0 or 1; `0xff` for global commands |
| 5..6 | Logical word address, little-endian |
| 7 | Word count |
| 8 | Payload length, 0..32 bytes |
| 9 onward | Payload, then CRC low byte and high byte |

Total length is exactly `11 + payload_length`, at most 43 bytes. CRC covers
everything before the CRC itself: initial value `0xffff`, reflected polynomial
`0xa001`, no final XOR. The check value for ASCII `123456789` is `0x4b37`.
CRC detects transmission errors; it is not authentication. Reject a truncated,
overlong, wrong-version or corrupt request before applying any command effects.

A response is `5a 01 sequence status payload_length payload... crc_lo crc_hi`.
Its CRC follows the same rule, and its unpadded length is `7 + payload_length`,
at most 39 bytes. READY means that the whole immutable response is available.
Malformed requests use their sequence byte if present, otherwise `0xff`.

To fetch a response, wait for READY, then send **40 bytes** in a separate CS
window: a zero marker followed by 39 dummy bytes. MISO returns a zero first byte,
the complete response, and zero padding to fill the window. Only an exactly
40-byte fetch consumes the response and clears READY. Short or overlong fetches
retain it, so the next fetch restarts at byte zero without re-executing the
command. A nonzero first MOSI byte while READY is high is ignored; it cannot
replace the pending response or execute another command. A zero-marker fetch
with no response returns zeros.

The model's `exchange(bytes)` represents one complete CS window and returns
the same number of MISO bytes. Requests return zeros. Command acceptance is
atomic between model ticks; response creation has no modeled wire or internal
processing latency. The RTL latches the transaction type at synchronized CS
assertion, rejects partial final bytes and acknowledges SRAM writes after they
finish. The [serial tests](../test/host/README.md) exercise these properties.

Only one command can be outstanding. Sequence numbers correlate responses;
there is **no deduplication or automatic replay guarantee for requests**. After
a lost response, fetch the retained response before sending another command.
If the device resets or its state is uncertain, reinitialize and reload rather
than blindly retrying a state-changing operation.

## Commands

Unless explicitly stated, address and count must be zero. Commands without a
listed payload require an empty payload. Core-specific commands accept only
core 0 or 1. Unused nonzero fields are errors, not ignored extensions.

| Code | Command | Fields and effect |
| --- | --- | --- |
| `00` | INFO | Global `ff`; returns geometry and protocol sizes |
| `01` | STATUS | Core; captures a coherent control-state response |
| `10` | BEGIN_PROGRAM | Core, payload: expected word count as u32; stopped only |
| `11` | WRITE_PROGRAM | Core, address: next word, count: 1..8, payload: count u32 words |
| `12` | COMMIT_PROGRAM | Core, payload: whole-image CRC as u16 |
| `13` | PROGRAM_STATUS | Core; returns expected words, accepted words and rolling CRC |
| `20` | WRITE_DATA | Core, address, count: 1..16, payload: count u16 words; stopped only |
| `21` | READ_DATA | Core, address, count: 1..16; stopped only |
| `30` | CONFIG_PINS | Core, payload: ownership byte then open-drain byte; stopped only |
| `31` | START | Core, address: entry word; valid image and stopped core required |
| `32` | STOP | Core; stops execution and releases its driven lanes |
| `33` | START_BOTH | Global `ff`, payload: core-0 and core-1 entry addresses as two u16 |
| `40` | READ_SNAPSHOT | Core; captures its existing first-failure record |
| `41` | ACK_SNAPSHOT | Core; unconditionally clears its current first-failure record |
| `42` | READ_SNAPSHOT_EXT | Core 0 or 1, zero address, zero count and empty payload. Read the record with the saved FIFO counts while running or stopped. |
| `50` | MAILBOX_STATUS | Global `ff`, read both counts even while programs are running |
| `51` | CLEAR_MAILBOXES | Global `ff`, empty both FIFOs only while both engines are stopped |
| `60` | CONFIG_MONITOR | Global `ff`, 12-byte configuration, accepted only while disarmed |
| `61` | ARM_MONITOR | Global `ff`, one byte, `00` to disarm or `01` to arm |
| `62` | READ_MONITOR | Global `ff`, empty request payload, 24-byte response |
| `63` | ACK_MONITOR | Global `ff`, empty request payload, acknowledge only the monitor record |

Both mailbox requests require zero address, zero count and no payload. A wrong
target returns BAD_CORE. Bad fields take precedence over CORE_RUNNING for a
clear. A successful clear returns no payload and preserves fault records.
Stopping or reloading a single engine retains queued data. For a fresh session
after an earlier run, stop both and clear before starting the new firmware.

Program and data addresses are in separate logical spaces. Check bounds before
truncating an address. The model permits capacities up to 65,536 words; INFO,
declared image lengths and upload cursors therefore use u32 even though word
addresses are u16. The wrapper implements 256 program and 256 data words
per core. Larger model configurations do not imply available silicon storage.

BEGIN requires a length of 1..program capacity. It immediately invalidates the
stopped target's old image, releases its outputs and starts a new upload. The
peer is untouched. WRITE requires contiguous chunks: its address must equal the
next cursor, its exact byte length must match count, and its entire range must
fit the declared image. Validate everything before changing any word or cursor.
No gaps, overlapping chunks or partial successful writes are allowed.

COMMIT requires all declared words and the correct CRC of the concatenated
little-endian program bytes. Only then is the image valid and startable. A failed
commit leaves it invalid; issue BEGIN to restart a bad upload. This is one-bank,
invalid-until-commit loading: it does **not** preserve the old image after BEGIN.
The Python staging list models the inactive contents of that bank; it is not a
second hardware image bank. Raw malformed instruction words may be loaded and
committed; the ISA's execution-time illegal-instruction rule still applies.

Successful commit follows `Machine.load`: registers/PC/wait state reset, while
data, pin ownership, output latch and any first-failure record are retained.
Output enables remain released. STOP retains the image and registers; START
sets the entry and clears the pending wait. START_BOTH validates both images,
stopped states and entries before changing either core. Both enter FETCH at the
same model boundary; failure starts neither.

Memory access to a running target is rejected so it cannot steal the
single SRAM port. Status and snapshot reads may run concurrently because they
capture control registers, not SRAM. Loading a stopped peer does not advance,
stall or change the running core in this model. In RTL the peer continues to
run during serial transfers. The Day 6 regression checks pin intervals through
a peer upload and the Day 7 wrapper test checks continued output during readback.

READ_DATA on an uninitialized word returns an oracle diagnostic. Do not turn
that into an assumed hardware feature without implementing validity tracking;
silicon software must initialize memory before reading it. ACK clears the
current record, not a record identified by an earlier read. Commands occur
between model ticks, so a new capture on the next tick can become the new first
record. In RTL a new capture on the acknowledgment edge takes priority.

## Response payloads

Successful writes/start/stop/acknowledgment return no payload. Query
PROGRAM_STATUS for upload progress. READ_DATA returns count little-endian u16
words. Fixed layouts are:

| Response | Bytes |
| --- | --- |
| INFO, 16 bytes | `[version=1, cores=2, max_payload=32, instruction_bytes=4, data_bytes=2, address_bytes=2, program_chunk=8, data_chunk=16]`, then program capacity u32 and data capacity u32 |
| STATUS, 24 bytes | running, program_valid, phase, wait_result; PC u32; loaded length u32; timestamp u32; owner, open_drain, output_latch, output_enable, upload_active, snapshot_valid, zero, zero |
| PROGRAM_STATUS, 10 bytes | expected words u32, accepted words u32, rolling CRC u16; inactive means `0, 0, ffff` |
| READ_SNAPSHOT, 12 bytes | valid, cause, source_core, sampled_pins; PC u32; timestamp u32; absent record is twelve zero bytes |
| READ_SNAPSHOT_EXT, 14 bytes | Bytes 0–11 match READ_SNAPSHOT. Bytes 12 and 13 are the saved 0→1 and 1→0 counts, each 0..2. An absent record returns fourteen zero bytes. |
| MAILBOX_STATUS, 2 bytes | `[count from core 0 to 1, count from core 1 to 0]`, each 0..2 |
| READ_MONITOR, 24 bytes | [Saved violation and current monitor flags](#timing-monitor-commands) |

MAILBOX_STATUS samples both queues at command dispatch. READ_SNAPSHOT_EXT
uses the counts just before either FIFO updates on the failure edge. The
order is the same for both cores. A full FIFO may be drained by the peer on
that very edge. The saved count is still two. A delayed or retried fetch
returns the response frozen at dispatch, even if firmware has since
acknowledged the record. Neither read acknowledges it. Use one extended read
to obtain the record and its counts together. Two separate reads can span an
acknowledgment and a new failure. Older devices return BAD_COMMAND for `42`.

The [recovery example](../daily_updates/Day22.md) retries a short response
after the firmware has acknowledged and replaced the record. It issues
a new extended read after the retry. An ACK has no record ID. Use one
owner for acknowledgment or stop the program before the host inspects
and clears a live slot. A delayed ACK can otherwise clear a newer fault.

Phase values: STOPPED=0, FETCH=1, EXEC=2, LOAD=3, WAIT=4, SLEEP=5.
Wait values: none=0, EVENT=1, TIMEOUT=2. Timestamp is the low 32 bits of the shared
tick count. Snapshot causes: WAIT_TIMEOUT=1, PC_RANGE=2, ILLEGAL_ENCODING=3,
DATA_RANGE=4, OPEN_DRAIN_HIGH=5, PIN_OWNERSHIP=6, MAILBOX_FULL=8 and
MAILBOX_EMPTY=9. Once captured into a pending
response, these bytes stay unchanged even if a core executes or its record is
acknowledged before the response is fetched. RTL additionally uses
`MEMORY_RESPONSE=7` for an unexpected instruction/data response failure; the
software machine does not produce that hardware integration diagnostic.

Status values: OK=0, BAD_FRAME=1, BAD_CRC=2, BAD_COMMAND=3, BAD_CORE=4,
BAD_FIELDS=5, CORE_RUNNING=6, ADDRESS_RANGE=7, BAD_COUNT=8, NO_UPLOAD=9,
UPLOAD_ORDER=10, UPLOAD_INCOMPLETE=11, IMAGE_CRC=12, NO_PROGRAM=13,
PIN_CONFLICT=14, UNINITIALIZED_DATA=15, INTERNAL_ERROR=16. Error payloads are empty. BAD_FRAME
includes unsupported protocol versions. Protocol validation rejections do not
mutate machine or upload state; they still create a response to report the
error. INTERNAL_ERROR is the RTL's downstream bus failure/timeout diagnostic;
reset/reload after it because already acknowledged writes cannot be rolled
back. UNINITIALIZED_DATA remains an oracle diagnostic: actual SRAM has no
initialized-word tracking. Initialize data before issuing a hardware read.

## Timing monitor commands

All four commands are available while either engine runs. Use target
`ff`, address zero and count zero. The host checks the target first
(BAD_CORE), then the field values, payload length and monitor state
(BAD_FIELDS). A rejected command leaves the previous settings and
record intact. Reset or chip disable clears the configuration, armed
state, pending measurements and saved record.

**CONFIG_MONITOR** takes twelve bytes. The two pins must differ and at
least one rule must be enabled. Both pairs of inclusive bounds must
be ordered, even for disabled rules. The detector ignores disabled
limits. All five timing values count synchronized samples.

| Offset | Configuration field |
| --- | --- |
| 0 | A in bits 2–0, B in bits 5–3, start level in bit 6 and response level in bit 7 |
| 1 | Enable WIDTH, WINDOW and MISSING in bits 0, 1 and 2 respectively. Bit 3 selects I2C mode, which requires start level zero. Bits 7–4 must be zero. |
| 2–3, 4–5 | Minimum and maximum pulse width, each little-endian u16 |
| 6–7, 8–9 | Minimum and maximum response interval, each little-endian u16 |
| 10–11 | Missing-event deadline, little-endian u16 |

**ARM_MONITOR** accepts `01` only after configuration. The first armed
sample establishes the baseline. Repeating `01` while already armed leaves
open measurements in progress. Sending `00` cancels them and discards
edge history. Disarming, reconfiguring and rearming all preserve a saved
violation. To start a fresh run, disarm, inspect and acknowledge any old
record, configure the rules, arm, then start the workload.

**READ_MONITOR** freezes the following bytes at command dispatch. A short
fetch can be retried without changing the response. An empty slot returns
zeros for bytes 0–22. Byte 23 always reports the state at dispatch, even
if the stored violation predates the latest configuration.

| Offset | Contents |
| --- | --- |
| 0 | Record valid, zero or one |
| 1 | Winning rule ID in priority order, WIDTH 1, WINDOW 2, MISSING 3 |
| 2 | All rule hits on the saved edge in the same bit positions as the enables |
| 3 | Synchronized GPIO byte |
| 4–7 | Winning interval as u32, with 65,536 denoting a saturated measurement |
| 8–11 | Shared timestamp as u32, wrapping modulo 2³² |
| 12–15, 16–19 | Core 0 and core 1 PCs, each a zero-extended 17-bit value in a u32 |
| 20 | Core 0 phase in bits 2–0, core 1 phase in bits 5–3 |
| 21 | Core 0 running in bit 0, core 1 running in bit 1 |
| 22 | FIFO counts before transfers, sent by core 0 in bits 1–0 and by core 1 in bits 3–2 |
| 23 | Configured in bit 0, armed in bit 1 |

Unused response bits are zero. The [record contract](timing-monitor.md#first-violation-record)
defines which sample wins. A new capture on the RTL read dispatch edge
becomes visible to the next read. Reading never acknowledges an event.
**ACK_MONITOR** clears only the current monitor record and leaves active
measurements running. A hit on the acknowledgment edge takes priority.
In the Python model, commands execute between ticks and the next sample
can immediately fill the slot.

The following byte-model example produces a two-tick pulse and a missed
deadline on tick 3. Both bits appear in the saved mask, with WIDTH winning.

```python
from emulator.host import Command, HostClient, HostEndpoint, encode_monitor_config
from emulator.model import Machine
from emulator.timing_monitor import RuleConfig

machine = Machine()
host = HostClient(HostEndpoint(machine))
config = RuleConfig(width=(3, 5), deadline=2)
host.transact(Command.CONFIG_MONITOR, payload=encode_monitor_config(config))
host.transact(Command.ARM_MONITOR, payload=b'\x01')
for pins in (1, 0, 0, 0x55):
    machine.tick(pins)
record = host.transact(Command.READ_MONITOR).payload
assert record[:12] == bytes.fromhex('01 01 05 55 02000000 03000000')
host.transact(Command.ACK_MONITOR)
```

## Bring-up sequence

1. Reset the device/link; read INFO and check version/capacity.
2. Set disjoint ownership and open-drain masks with CONFIG_PINS.
3. BEGIN each image, send sequential WRITE_PROGRAM chunks, verify COMMIT.
4. Initialize all required data words through WRITE_DATA.
5. START individually or START_BOTH after validating both programs.
6. Read STATUS and first-failure records during execution; STOP before reading
   working RAM or replacing firmware. Acknowledge records explicitly.

`HostClient` implements the request/fetch exchange, sequence correlation and
chunked loading against `HostEndpoint`; it is a simulation client, not a USB/SPI
hardware driver. Follow [Day 3](../daily_updates/Day3.md) to run the complete software demo.
