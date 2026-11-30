# SRAM adapter verification

Run from the repository root in a Linux environment with Python 3.11+, Icarus
Verilog and Yosys:

```sh
python tools/run_memory_rtl.py
```

The runner downloads and verifies the two SRAM Verilog files at the pinned IHP
PDK revision, compiles `tb_memory` with `FUNCTIONAL`, executes it and checks the
synthesized structure for two retained SRAM instances. After the models have
been fetched, `--offline` repeats the checks without downloading files.

`tb_memory.v` drives already synchronized requests into `mpe_dual_memory`. Its
reference array is a scoreboard, not a RAM connected to the design. The design
under test instantiates the actual pinned IHP macro and its functional model.

## Directed cases

| Case | What fails if the behavior is wrong |
| --- | --- |
| Unknown memory and reset control | Unwritten program/data bits are initialized or hidden incorrectly |
| Program/data boundaries and masks | Address 0 or 255 aliases, upper instruction bits are lost, or a data write changes upper padding |
| Host address and selector rejection | Addresses 256/65535 or core selectors 2/3 reach a real word |
| Simultaneous core reads | Independent banks cannot respond on the same edge, or illegal core program writes succeed |
| Core store/load/idle schedule | Data stores/read responses take the wrong edge or stale data is marked valid |
| Ownership and idle responses | A nonowner changes memory, blocks the owner, or leaves acknowledgment asserted on an idle edge |
| Read latency and sampled selection | Read data appears an edge late or changing request fields changes an accepted response |
| Reset and SRAM retention | A reset-time request writes memory, responses survive reset, or RAM is assumed erased |
| Peer loading and handoff | Loading the stopped peer stalls/corrupts an active core, or ownership changes at the wrong edge |
| Seeded mixed requests and readback | Any result differs from the independent transaction scoreboard during random traffic or final full readback |

The randomized case initializes every logical word, applies 500 mixed cycles
with seed `0x1badf00d`, and reads back all 1,024 physical words through their
logical interfaces. It varies ownership, addresses, data, read/write direction,
invalid selection and concurrent core requests. A fixed xorshift generator
makes that stimulus reproducible without simulator-specific random behavior.

The mask test makes one explicitly labeled test-only deposit into the unused
upper data halfword and verifies that a real low-half write preserves it. It
also verifies that upper halves retain unknown values when not initialized.
The deposit is not a proposed hardware initialization mechanism.

Each accepted edge is checked after nonblocking assignments settle. Responses
are also checked while request fields change between edges. Failures terminate
simulation with a nonzero exit; successful cases print `CASE_PASS`, followed by
one `MEMORY_RTL_PASS` line containing the case/assertion totals.

## Limits

The clock period in this test is only a simulation stimulus. `FUNCTIONAL`
omits macro timing checks, so a pass establishes neither a supported frequency
nor physical timing closure. The test does not implement a processor state
machine, SPI pins, CRC loading, CDC, program-valid tracking or SRAM power
connections. Those remain separate integration and physical-verification gates.
