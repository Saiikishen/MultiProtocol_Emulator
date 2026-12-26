# Processor and dual-core RTL contract

Updated 26 December 2026. `src/mpe_core.v` implements all 31 operations in the provisional
[ISA](isa-v0.1.md). `src/mpe_dual_core.v` instantiates two copies and connects
them to the Day 4 private SRAM banks. The integration has a direct, synchronous
control and memory interface for verification and bring-up. It is not the serial
SPI host interface described by the separate byte-level host contract.

[Day 5](../daily_updates/Day5.md) records the direct-interface tests. The [Day 6 controller](host-rtl.md)
drives these internal ports from serial commands. The [Day 7 wrapper](../src/project.v)
exposes the combined system through the Tiny Tapeout pins. See [Day 7](../daily_updates/Day7.md)
for the wrapper tests and physical build status.

## Engine state and execution

Each engine has eight writable 16-bit registers, a 17-bit PC, 256 instruction
words, 256 data words and its own execution/control/failure state. The physical
memory allocation is fixed to the Day 4 adapter's 512x32 macro. `loaded_words`
is nine bits so 256 instructions are representable. The wider PC preserves
fall-through to 256 for a subsequent range fault rather than silently wrapping.
The source is reused for both engines; the two SRAM ports are independent.

The state codes match the model: STOPPED=0, FETCH=1, EXEC=2, LOAD=3, WAIT=4,
SLEEP=5. FETCH samples an instruction read at an edge. During the resulting
cycle, the SRAM output feeds the decoder. EXEC consumes that response at the
following edge. There is no additional instruction-register stage. LD issues a
data read at EXEC and writes its destination at LOAD. ST issues its write at
EXEC. Ordinary instructions and ST therefore require two execution ticks; LD
requires three, assuming the documented fixed-latency adapter response.

Canonical instruction-field checks match the assembler/model: unused fields
must be zero; registers and pins are 0..7; shifts are 0..15; WAIT's level is 0/1;
PIN's operation is LOW/HIGH/Z. A malformed encoding faults before any register,
pin or data-memory effect. Data addresses are checked before narrowing. A taken
invalid branch faults on EXEC, an untaken invalid target is harmless, and
falling past the loaded image faults on the following FETCH. HALT retains its
own PC and releases output enables.

WAIT uses a 16-bit remaining-tick counter. It checks the event first at EXEC;
timeout zero is an immediate poll. Later WAIT edges check the event before a
remaining count of one expires. This gives the event priority at the exact
deadline without relying on a nonwrapping timestamp. SLEEP similarly consumes
exactly its immediate number of additional ticks. Neither stalls the other
engine. WAIT result values are none=0, EVENT=1 and TIMEOUT=2.

The common `timestamp[31:0]` input is sampled when a record is captured. The
enclosing `mpe_system` supplies a shared system-tick counter. Wait and sleep
duration counters are independent of timestamp wrap.

## Inter-core FIFO datapath

Two `mpe_mailbox` instances in `mpe_dual_core.v` each hold a head, a tail and
a two-bit occupancy. Sender 0 owns `mailbox_counts[1:0]` and sender 1 owns
`mailbox_counts[3:2]`. Each receiver reads only the peer's head. Ready and
valid depend solely on registered counts. Simultaneous push and pop at count
one return the old head and install the new word without changing the count.

SEND and RECV reuse the WAIT phase and countdown. The engine saves a register
index and wait kind so the SRAM response can expire. Legal EXEC or pending
WAIT can issue a transfer. An accepted STOP suppresses it. Timeout causes
MAILBOX_FULL (8) and MAILBOX_EMPTY (9) are nonfatal. The host can read live
counts or the [counts at the first failure](../daily_updates/Day12.md). See [Day 11](../daily_updates/Day11.md)
for timing and [bounded FIFO checks](../reports/day11_formal.json).

## Direct synchronous control port

The top accepts `control_req`, `control_op[2:0]`, `control_core[1:0]` and
`control_value[31:0]`. Requests and all fields must be stable before the rising
edge. Registered `control_ack` means success and `control_error` means rejection;
they are mutually exclusive and clear when no corresponding request is sampled.
A high request held across edges repeats the operation. There is no ready/valid
queue, serial framing, sequence correlation or CRC at this interface.

| Operation | Code | Target and value | Acceptance and effect |
| --- | --- | --- | --- |
| BEGIN | 0 | Core 0/1; value zero | Stopped target; invalidate image, set upload-active, clear loaded length and release outputs |
| COMMIT | 1 | Core 0/1; value 1..256 | Stopped target with active upload; accept trusted image length, mark valid and finish upload |
| CONFIG | 2 | Core 0/1; owner in bits 7:0, open-drain mask in 15:8 | Stopped target; open-drain subset and disjoint peer ownership required; bits 31:16 zero |
| START | 3 | Core 0/1; entry in 15:0 | Stopped, valid image, entry below loaded length; bits 31:16 zero |
| STOP | 4 | Core 0/1; value zero | Cancel execution and current memory request; release outputs |
| ACK | 5 | Core 0/1; value zero | Clear this engine's previous first-failure record without pausing execution |
| START BOTH | 6 | Target 3; core-0 entry in 15:0, core-1 entry in 31:16 | Validate both stopped, valid images and entries before starting either |
| CLEAR MAILBOXES | 7 | Target 3, value zero | Both engines stopped and no memory request. Empty both FIFOs and retain all snapshots |

Invalid targets and nonzero reserved value fields are rejected. Rejected
commands do not pause execution or alter registers, pins, memory, waits or
failure records. Their error response is still produced. There is one control
request per edge, so ownership checks compare against the peer's existing mask;
there is no simultaneous two-core configuration update.

COMMIT is a **trusted internal handoff**, not a complete loader. It checks the
declared range and upload-active state but does not count written words, detect
holes, enforce sequential chunk order or verify image CRC. The serial loader
establishes these properties before requesting COMMIT. The direct-interface
test harness writes complete images before using this interface.

COMMIT clears registers, PC, wait result and pending execution state, retaining
data RAM, output latch, ownership, open-drain mask and any unacknowledged failure
record. BEGIN retains PC, wait result and output latch but invalidates the old
image. STOP retains the image, registers and wait result. START selects its
entry, clears the old wait result and schedules FETCH on the **next** edge. A
START edge itself does not execute FETCH. The peer can advance on every one of
these edges.

STOP takes precedence over the target's instruction step. It gates its memory
request combinationally before the edge, so stopping an EXEC/ST prevents the
store rather than merely clearing `running` after SRAM has sampled it. ACK
instead takes effect alongside the normal execution step. If that edge captures
a new timeout/fault, the new record wins over acknowledgment of the old one.

## Host memory access and port handoff

`host_req`, `host_core[1:0]`, `host_write`, `host_data_space`, `host_addr[15:0]`
and `host_wdata[31:0]` use the [Day 4 memory protocol](memory-rtl.md).
The host may read program/data and write data only while the selected engine is
stopped. Program writes additionally require upload-active status established
by BEGIN. Data writes use only the low 16 bits. Core selectors 2/3 and addresses
outside 0..255 are rejected without aliasing into another bank or word.

Control and host-memory requests must be serialized. If both request strobes
are asserted at the same edge, **both are rejected** before either has a control
or host-memory effect. Running engines continue normally, including a scheduled
ST. This makes a conflicting STOP-plus-host-write request visibly invalid
rather than granting ownership during an ambiguous edge.

To replace an image, STOP and observe its response, BEGIN, issue and complete
all program writes, then COMMIT and finally START. Do not assert those requests
on the same edge. A response to a previous SRAM read remains correctly routed
when the caller presents the next target or address. The running peer continues
to use its private port during valid host access to a stopped target.

## Pins reset and first-failure records

Both engines observe the same already synchronized `pins_in[7:0]`. Disjoint
ownership masks prevent simultaneous drivers. `pins_out` ORs each private latch
masked by its output enable; `pins_oe` ORs the enables. Unowned output-latch bits
can change internally but are not driven. An open-drain lane may only drive low
or release. DIR ownership checks precede open-drain checks, matching the model's
fault priority. PIN performs its latch/enable update atomically.

Asserting `rst_n=0` asynchronously clears core/control/record state, invalidates
images and releases outputs. The SRAM adapters suppress requests during reset
but do not erase RAM. The enclosing `mpe_system` synchronizes reset release
and gates outputs when Tiny Tapeout `ena` is low. Initialize all data used by
firmware after reset.

First records contain valid, cause, PC, timestamp, sampled pins and the two
FIFO counts before transfers on the failure edge. Both cores sample the same
registered counts. A later pop, push or mailbox clear cannot change a saved
record. An ACK or reset clears the saved counts with the other fields. The core
index is implicit in the separate record bank. Existing causes retain the
host-model codes: WAIT_TIMEOUT=1, PC_RANGE=2, ILLEGAL_ENCODING=3, DATA_RANGE=4,
OPEN_DRAIN_HIGH=5, PIN_OWNERSHIP=6. A timeout captures a record and continues;
fatal faults stop that core and release its outputs while preserving register
values, output latch and the faulting PC. Later events cannot overwrite a valid
unacknowledged record. HALT and STOP are not faults.

The RTL reserves cause 7, MEMORY_RESPONSE, for a missing/error response when an
instruction or LD response is due. It is a fail-closed hardware-integration
diagnostic, not a new ordinary model instruction outcome. Legal traffic through
the included fixed-latency adapter cannot generate it. The serial controller
includes this cause in READ_SNAPSHOT and the host codec recognizes it.
Uninitialized data reads remain unknown in four-state simulation; the Python
oracle's `ModelError` is not implemented as SRAM validity hardware.

## Observation ports and remaining work

`mpe_dual_core` exposes packed state for verification and host status capture.
Core 0 occupies the low slice of every packed field. The signals `running`,
`program_valid`, `upload_active` and `snapshot_valid` use one bit per core.
`loaded_words` uses nine, `phase` three, `pc` and `snapshot_pc` seventeen,
`wait_result` two, `snapshot_cause` four, each pin/latch/mask eight, and
`snapshot_timestamp` thirty-two. `registers[255:0]` contains 128 bits per core,
with R0 in that core's lowest 16 bits. These signals stay inside the wrapper.
`snapshot_mailbox_counts[7:0]` carries four bits per core. The low two bits
in each group describe the FIFO sent by core 0. The upper two describe
the FIFO sent by core 1. READ_SNAPSHOT_EXT returns these counts with the
same fields as READ_SNAPSHOT. MAILBOX_STATUS still reads the live queues.

In [`mpe_system`](../src/mpe_system.v), the [monitor](monitor-integration.md)
shares `pin_sync` and the timestamp with both cores. It observes their
live PCs, phases, running flags and FIFO counts before either engine
updates. Its SPI acknowledgment is independent of both core ACKs.
The [direct-control test](../test/core/tb_monitor_cores.v) checks all three
records together. Physical timing and SRAM power checks must be repeated
for the integrated design.
