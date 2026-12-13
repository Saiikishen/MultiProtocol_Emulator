# Provisional ISA and cycle contract v0.1

First published 25 November 2026. The [processor RTL](core-rtl.md) implements
all 29 instructions. The [Tiny Tapeout wrapper](../src/project.v) connects two
cores to private SRAMs and a serial loader. See [Day 7](../Day7.md) for the
integrated build status. This ISA remains provisional while firmware sizing
and physical timing are evaluated.

## Candidate state and encoding

Each of two engines has eight 16-bit unsigned registers R0-R7, a word-addressed
PC, private program/data storage and independent execution state. R0 is writable.
Arithmetic wraps modulo 65536; no arithmetic flags or hidden carry state exist.
Each RTL core stores 256 32-bit instructions and 256 16-bit data words.
The Python model defaults to these capacities and allows 1 to 65,536 words
per space. Both cores together expose 24,576 logical storage bits, excluding
registers and diagnostics. The [SRAM mapping](memory-rtl.md) explains how the
two 512x32 physical banks provide that storage.

Each instruction is `[opcode:8, a:4, b:4, immediate:16]`. The opcode values are
defined in `emulator/isa.py`; unused fields must be zero. Registers are 0-7,
virtual pins are 0-7, and shifts are 0-15. Unknown opcodes, reserved bits and
invalid fields fault on EXEC. Addresses and targets are word indices, not bytes.
The assembler writes one eight-digit hexadecimal word per line. Binary export
uses four little-endian bytes per instruction. The [host protocol](host-interface.md)
defines how those bytes are framed, checked and loaded over SPI.

| Opcode (hex) | Assembly | Effect |
| --- | --- | --- |
| 00, 01 | NOP; HALT | No operation; stop this engine and release its outputs |
| 02, 03 | LDI Rd, imm; MOV Rd, Rs | Load immediate; copy register |
| 04-06 | ADD Rd, Rs; ADDI Rd, imm; SUB Rd, Rs | Modulo-65536 arithmetic |
| 07-0B | AND Rd, Rs; ANDI Rd, imm; OR Rd, Rs; XOR Rd, Rs; XORI Rd, imm | Bitwise operations |
| 0C-0D | SHL Rd, n; SHR Rd, n | Logical shifts, zero fill |
| 0E-0F | LD Rd, Ra; ST Rs, Ra | Read/write private data at address held in Ra |
| 10-12 | IN Rd; OUT Rs; DIR Rs | Sample input byte; set output latch; set enable mask |
| 13-15 | JMP target; JZ Rs, target; JNZ Rs, target | Absolute branches |
| 16 | WAIT pin, level, timeout | Bounded wait for a sampled pin level |
| 17-18 | JEV target; JTO target | Branch on the most recent WAIT result |
| 19-1A | SLEEP ticks; ACK | Delay; acknowledge this engine's first-failure record |
| 1B | PIN pin, LOW/HIGH/Z | Atomic output value/enable change for one pin |
| 1C | BLTU Ra, Rb, target | Branch if Ra is unsigned-less-than Rb |

LD/ST use a=destination/source register and b=address register. BLTU uses a/b
for compared registers and immediate for target. WAIT uses a=pin, b=level0/1
and immediate=timeout. PIN uses a=pin, b=LOW0/HIGH1/Z2 and immediate=0.
OUT/DIR/IN use a=register. JZ/JNZ use a=register and immediate=target. All
other forms follow their listed operands; unused fields remain zero.

## Tick and memory semantics

`Machine.cycle` is an unbounded trace index, starting at zero; the visible
timestamp is its low 32 bits. `tick(inputs=0xff)` supplies the same already-
synchronized input byte to both engines. Input synchronization, pad delays and
analog bus resolution are outside this model. Both engines evaluate that frozen
sample; outputs are observed only after both advance. Execution order cannot
create a same-tick input advantage.

Ordinary instructions take FETCH then EXEC. Each tick uses the current cycle
then increments it: starting at cycle zero gives FETCH at zero and EXEC at one.
The first tick after start fetches PC=entry; the next executes it. Effects and
PC update occur on EXEC. Taken and
untaken branches both take two ticks. A taken out-of-image target faults on the
branch's EXEC edge; falling off the image faults on the next FETCH. PC does not
silently wrap at 65536. The RTL retains a 17-bit PC and checks the loaded
length before each fetch.

LD checks/captures address on EXEC and commits the synchronous memory response
on one extra LOAD tick (three ticks total). ST writes on EXEC (two ticks).
Data RAM is uninitialized after reset. Reading a never-written location raises
`ModelError`, a software-oracle diagnostic, not a promised hardware validity
trap. Firmware must initialize memory it reads. Raw loader words may be malformed
so illegal-encoding behavior can be exercised by the model.

## Wait and delay boundaries

WAIT checks its condition first on EXEC at cycle C. The deadline is C+timeout.
While waiting it samples on every system tick, without blocking the peer. An
event sampled exactly on the deadline wins. Timeout zero is an immediate poll.
WAIT sets a separate result EVENT or TIMEOUT; JEV/JTO inspect it without clearing
it. Before any WAIT, both predicates are false. Timeout is nonfatal and captures
a first-failure record. Subsequent execution continues on the next FETCH edge.
An immediately following JEV/JTO therefore executes two ticks after resolution.
Output latches/enables hold during WAIT and SLEEP.

SLEEP adds exactly its immediate value in stall ticks after EXEC; zero adds no
stall. For example, PIN at C, SLEEP14, PIN produces the second pin effect at
C+18: two ticks for SLEEP, fourteen stalled ticks, two for the next PIN. Delay
constants must include instruction overhead; no bus frequency is implied.

## Pins, reset and failure records

The eight virtual lanes map directly to [Tiny Tapeout GPIO 0 through 7](pin-map.md).
Host configuration assigns disjoint ownership masks while the affected engine is
stopped. Open-drain masks must be subsets of ownership. Both engines may read
all lanes. IN zero-extends its input byte. OUT and DIR consume register bits7:0
and ignore bits15:8. DIR may enable only owned pins. OUT changes the private low-byte
latch; unowned latch bits have no physical effect. Enabling/driving a high value
on an open-drain lane faults; use PIN LOW or PIN Z for open-drain sequences.
PIN rejects unowned lanes. PIN atomically changes latch/enable; Z clears enable
without changing the latch. Reset, stop, HALT and fatal faults release outputs.

Reset resets the model cycle counter to zero, invalidates program images,
clears registers, controls, ownership and
failure records, and makes data uninitialized. Loading an image is legal only
while stopped, resets its registers/PC/wait result, releases outputs and retains
data, the output latch, ownership and any unacknowledged record. HALT retains
its own PC for inspection. Start rejects an already-running
or waiting engine. Start chooses a valid entry point,
preserves registers/data, clears WAIT result and begins FETCH. Stop cancels any
pending operation. The model's load API takes no ticks. In the integrated
system, the running peer continues to execute while SPI transfers load a
stopped engine. After power loss or disable, both images must be reloaded.

The first timeout or fatal fault captures immutable source, cause, instruction
PC, timestamp and sampled pins. Later failures cannot overwrite it. ACK clears
only the executing engine's record. A host acknowledgment happens between ticks,
so a new capture on the next tick wins. Fatal encoding/address/ownership/drive
faults stop only the affected engine. HALT and explicit stop are not faults.

## Deliberately deferred

The Python load/start/stop APIs provide direct model controls. The separate
[serial loader](host-rtl.md) validates the image before starting an RTL core.
Mailboxes/FIFOs, monitor rules, full snapshot occupancy fields, UART RX, complete
SPI/I2C stacks and the Modbus server are not implemented in this milestone.
This model covers instruction timing, bounded GPIO waits, basic fault capture
and independent execution. Change/version this contract if real memory latency
or physical costs require it; do not claim it is frozen for fabrication.

## Assembly and model commands

Use Python 3.11 or newer; this milestone needs only the standard library.
Assembly labels are case-sensitive; opcodes/registers/LOW/HIGH/Z ignore case.
Comments begin with `;` or `#`. Operands are comma-separated. Numeric literals
may be decimal, `0x` hexadecimal or `0b` binary. Only ADDI accepts signed
immediates (-32768..65535, encoded modulo65536); other immediates are unsigned.
There are no macros, expressions or assembler directives in this version.

```sh
python -m unittest discover -s tests -v
python -m emulator.assembler firmware/examples/uart_tx.asm -o reports/local/uart_tx.hex
python tools/report_model.py --output reports/local/model_examples.json
```

Create `reports/local` before writing the assembler output on a fresh checkout.
`Machine.load`, `configure_pins`, `write_data`, `start`, `stop`, `acknowledge`
and `reset` are host-model methods. `tick(inputs)` returns a frame containing
cycle, wrapped timestamp, input sample, driven output value and enable mask.
Frame output bits outside the enable mask are zero; the harness supplies
pull-ups and resolves external bus levels before passing a later input sample.
