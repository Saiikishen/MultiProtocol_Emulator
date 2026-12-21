# Day 2: executable instruction-set proposal

25 November 2026. This contribution turns the planned engine behavior into a
small assembler and a cycle-explicit Python model. The Verilog top remains the
Tiny Tapeout adder. Model results below do not describe fabricated hardware.

## Baseline evidence is now complete

The [8x4 CMOS5L run](https://github.com/Saiikishen/MultiProtocol_Emulator/actions/runs/44458164500)
passed GDS generation, all 10 precheck cases and its gate-level test. The
[saved summary](../reports/baseline_results_8x4.json) records source, PDK, GDS hash
and warnings. Logic/buffer standard cells occupy 821.923 square micrometers;
the much larger filler area is reported separately. This adder has no sequential
clock path, so its passing checks establish neither a core frequency nor SRAM fit.

## What we built

- A provisional [ISA/cycle contract](../docs/isa-v0.1.md): 29 operations, eight
  16-bit registers and fixed 32-bit instructions.
- A [two-pass assembler](../emulator/assembler.py) with labels, strict input
  validation, hexadecimal output and little-endian binary export.
- A [two-engine model](../emulator/model.py) with explicit fetch/execute/load
  timing, independent state, pin ownership, bounded waits and first-failure records.
- Independent tests for instruction boundaries, raw malformed encodings,
  reset/reload, timeout ties, snapshot retention and peer timing isolation.

Ordinary instructions take two model ticks. A data load takes three. WAIT
samples every tick and gives an event priority on an exact deadline tie. The
model rejects uninitialized reads as an oracle diagnostic, not a claimed silicon
trap. Logical host APIs are not verification of the future SPI loader.

## Programs and measurements

| Example | Program words | Program bytes | Ticks through HALT in reported fixture |
| --- | ---: | ---: | ---: |
| UART TX: one 8N1 byte | 33 | 132 | 188 |
| Open-drain SCL release/wait primitive | 9 | 36 | 26 |
| Modbus CRC kernel: six input bytes | 22 | 88 | 731 |

See [the reproducible measurement report](../reports/model_examples_v0.1.json) for
file hashes, GPIO transitions and initialized data locations. Default memories
are candidate model capacities, not measured requirements for complete stacks.
The CRC result's address255 is a fixture choice, not a minimum-memory argument.

UART tests decode all 256 byte values and check every 16-tick frame cell, including
output-enable continuity. The same trace is required with a peer that waits,
stops and reloads. SCL tests cover just before/on/after the deadline and no event.
The CRC kernel is checked against an MSB-first reference and fixed examples;
it does not implement RTU framing, responses or wire serialization.

The CRC polynomial and initialization follow appendix B of the
[Modbus Serial Line Guide](https://www.modbus.org/file/secure/modbusoverserial.pdf).
This is a short computation example, not a complete Modbus implementation.

## Run and inspect it

Use Python 3.11 or newer from the repository root. No extra packages are needed.

```sh
python -m unittest discover -s tests -v
python -c "from pathlib import Path; Path('reports/local').mkdir(parents=True, exist_ok=True)"
python -m emulator.assembler firmware/examples/uart_tx.asm -o reports/local/uart_tx.hex
python tools/report_model.py --output reports/local/model_examples.json
```

Read the ISA contract, then trace the first UART PIN at cycle7, its start bit at
cycle25 and the first data bit at cycle41. Instruction overhead is included in
the delays. To explore failures, change the SCL event cycle in its test from19
to20: the result changes from EVENT to TIMEOUT, while the peer can keep running.

## What remains before emulator RTL

Define the physical pin map and actual host-SPI register/command format. Model
larger protocol workloads to choose storage and verify real CMOS5L memory views.
Then implement and test the loader/core skeleton and compare one-core/two-core
physical builds. Mailboxes, full monitor rules, UART RX and complete protocol
stacks remain future work. The candidate ISA can change when those measurements
expose a requirement or cost.

AI assisted the implementation, documentation and review. Checks include fixed
instruction words, independent waveform/CRC expectations, adversarial boundaries
and review by separate agents; agreement among agents alone is not verification.
