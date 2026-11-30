# Day 4 SRAM adapter contract

30 November 2026. `src/mpe_core_memory.v` connects one core and its stopped-core
host access to the exact IHP `RM_IHPSG13_1P_512x32_c2_bm_bist` macro.
`src/mpe_dual_memory.v` instantiates two independent banks and decodes one host
request to core 0 or 1. This is the first synthesizable memory integration layer;
the execution cores and serial host interface remain to be implemented.

The Tiny Tapeout top, `src/project.v`, is still the adder baseline. These modules
are tested separately. They have not yet been placed, routed, or added to a
passing SRAM-containing Tiny Tapeout submission. The prior adder GDS result
does not apply to them.

## Address spaces and macro signals

Each bank maps logical program addresses 0..255 to physical words 0..255 and
logical data addresses 0..255 to words 256..511. `data_space=0` selects program;
`data_space=1` selects data. All request addresses are 16 bits. The full upper
eight bits must be zero before a request can enable the SRAM, so addresses 256
or 65535 cannot alias onto valid words.

Program reads and host writes use all 32 bits. Data writes enable only mask bits
15:0; the upper half is preserved, not cleared. Data reads return the low 16 bits
with a zero upper half. Program writes use mask `0xffffffff`; data writes use
`0x0000ffff`. The upper halves of initially unwritten data words remain unknown
in the PDK functional model.

`A_CLK` always receives the shared system clock. `A_MEN` is asserted only for a
valid accepted request outside reset. `A_WEN` and `A_REN` are mutually exclusive:
there is no write-through read. `A_DLY` is tied high. All BIST inputs, including
the alternate clock, are tied low. BIST is not a second concurrent memory port.

The pinned simulation inputs are the
[macro wrapper](https://github.com/IHP-GmbH/IHP-Open-PDK/blob/89d42ee6d2fd9b50b86a1aada6fee6673c3e6008/ihp-sg13g2/libs.ref/sg13g2_sram/verilog/RM_IHPSG13_1P_512x32_c2_bm_bist.v)
and [shared behavioral model](https://github.com/IHP-GmbH/IHP-Open-PDK/blob/89d42ee6d2fd9b50b86a1aada6fee6673c3e6008/ihp-sg13g2/libs.ref/sg13g2_sram/verilog/RM_IHPSG13_1P_core_behavioral_bm_bist.v)
at revision `89d42ee6d2fd9b50b86a1aada6fee6673c3e6008`.
Simulation defines `FUNCTIONAL`; this selects the PDK's own synchronous model,
not a project-authored substitute. For structural synthesis, declare the macro
as a black box and retain two instances. Do not synthesize the functional array
into registers and call that SRAM integration.

## Request and response interface

The single-bank adapter has matching core and host request groups:

| Signal | Meaning |
| --- | --- |
| `*_req` | A request is presented at the next rising system-clock edge |
| `*_write` | One for write, zero for read |
| `*_data_space` | One for data, zero for instructions |
| `*_addr[15:0]` | Logical word address, valid range 0..255 |
| `*_wdata[31:0]` | Write value; only the low half is used for data |
| `*_ack` | The sampled request succeeded |
| `*_error` | The sampled request was rejected with no memory access |
| `*_rdata[31:0]` | Read value during a successful read response; zero otherwise |

`ack` and `error` are mutually exclusive. Their OR indicates a response to the
request sampled at that edge. A successful write has `ack=1`, `error=0` and
`rdata=0`; a rejected request has `ack=0`, `error=1` and `rdata=0`. There is no
request queue or backpressure. Hold request fields stable before the edge and
sample the response after clock-to-output settling. A request held high across
multiple edges requests the operation repeatedly; future command logic must
generate the intended system-clock strobes.

The dual wrapper packs core 0 in the low slices: bit 0 for one-bit controls,
`core_addr[15:0]`, and `core_wdata/rdata[31:0]`. Core 1 uses bit 1 and the upper
slices. The host port is not packed. Its two-bit `host_core` accepts only 0 or 1;
2 and 3 produce an error without accessing either SRAM. The response is routed
using each bank's captured read qualification, so changing the live host core
selection after an edge cannot redirect the response to another bank.

This adapter accepts already synchronized controls. It does not implement CS,
SCK, bytes, CRC, READY, program loading validity, image length or first-failure
records. Those remain responsibilities of the planned host/core control RTL.

## Ownership and simultaneous access

| State sampled before the edge | Core request | Host request |
| --- | --- | --- |
| `core_running=1` | Accept valid instruction reads or data reads/writes | Reject |
| `core_running=0` | Reject | Accept valid instruction/data reads or writes |
| Reset asserted | Suppress, with no response | Suppress, with no response |

The executing core cannot write program space, even if other request fields
are valid. The current ISA's ST instruction writes only data; future decoding
must honor that separation. Host program writes require a stopped target.

If both requesters assert in one cycle, the current owner's valid request may
succeed while the nonowner receives an error. A bad owner request does not give
the other requester permission to use the port. There is no hidden arbitration
stall. Core 0 and core 1 can read or write their own banks at the same edge.
Host access to stopped core 1 can proceed concurrently with core 0's memory
traffic, and vice versa.

Ownership must be stable before the sampling edge. When a future core is
stopped by a control-register update at an edge, its old running state still
governs requests sampled on that edge. Deassert its request and present the host
request on a subsequent edge. Do not acknowledge STOP to the byte-level host
until outstanding core access is quiescent. Starting similarly requires the
last host write to have completed before the first core fetch. The adapter has
no pending multi-cycle transaction to drain, but it does not implement that
outer control sequencing for its caller.

## Read timing and reset

Present a read address and controls before edge E. The SRAM samples E, then its
registered `A_DOUT` and the adapter's `ack`/read qualification update after E.
The value is available during E..E+1 and can be consumed at E+1 by the caller.
Changing input address, data-space selection or host target after E does not
change that response. A second request may be presented for E+1; it produces
the following response after E+1. No extra output-data register is inserted.

This timing supports the proposed FETCH at E / EXEC at E+1 schedule and an LD
address at EXEC followed by a LOAD commit at the next edge. It does not prove a
particular clock frequency. Macro clock-to-output, decode/setup paths and
routing still need characterized timing analysis.

`rst_n` asynchronously clears response flags and masks request acceptance.
Responses and read outputs become zero during reset; SRAM contents are not
reset. A request presented only during reset has no effect. After reset,
previously written physical values may still be present, but future control RTL
must invalidate program status and require reload before execution. Reset
release must be synchronized by the enclosing design; this module does not
include a reset synchronizer. Do not change reset or ownership at an active
edge and interpret simulator scheduling as a hardware guarantee.

An uninitialized read is acknowledged normally and exposes unknown data in
four-state simulation. The Python machine's uninitialized-data error is an
oracle diagnostic, not hardware validity tracking implemented here. Host or
firmware must initialize every data word before using it.

## Verification and remaining integration

The standalone testbench exercises both SRAM instances using the exact pinned
functional views. Required cases include first/last addresses, rejection before
address narrowing, independent program/data windows, both write masks,
synchronous read latency, unknown reads, reset suppression/retention, switching
ownership, concurrent accesses and rejection without partial side effects.
It must also verify that the response survives changing the next request's
fields and that continuous core traffic is unchanged while the peer is loaded.

Still required before claiming full physical feasibility:

- Implement actual engine and host control RTL and differentially test the
  FETCH/EXEC/LOAD schedule, stopped-image validity and serial loading behavior.
- Include exact GDS/LEF/CDL/Liberty views in the Tiny Tapeout flow and connect
  `VDD!`, `VDDARRAY!` and `VSS!` in the physical power network. The functional
  Verilog interface has no power pins and cannot verify those connections.
- Resolve the fast SRAM corner's -55 C characterization versus the flow's -40 C
  corner label; record the selected mapping and assumptions.
- Place both macros with legal orientation, halos and Metal4 power access; run
  extraction, setup/hold checks, DRC/LVS/antenna and Tiny Tapeout precheck.
- Run RTL and gate-level system tests, compare one-core/two-core/full-feature
  builds, and size complete firmware and working buffers before memory freeze.

The [Day 3 memory study](memory-plan.md) retains the detailed capacity and
physical-source evidence; it is a historical planning result, not a physical
pass for this new RTL.
