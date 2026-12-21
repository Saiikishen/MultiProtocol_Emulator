# Day 10 · Electrical repair on the dual-core route

21 December 2026 · 8×4 IHP CMOS5L · 50 ns clock · two 512×32 SRAMs

**The selected local route has no reported slew, capacitance, fanout,
setup or hold violations in any of the three extracted timing corners.**
The worst hold margin rose from 8.317 ps to 90.552 ps. The RTL, ISA, pin
map, clock period and timing constraints stayed the same.

## What GitHub verified

[Day 9 commit `53224a3`](https://github.com/Saiikishen/MultiProtocol_Emulator/commit/53224a3deefa6a70437aef097a2a1bd318c79d02)
passed all six push workflows. The [GDS run](https://github.com/Saiikishen/MultiProtocol_Emulator/actions/runs/50640099418)
includes ten passing Tiny Tapeout prechecks and the gate-level pin test.
The [downloaded submission comparison](../reports/day9_ci.json) matched
all 21 selected metrics against the local Day 9 build. The netlist and
LEF match byte for byte. The GDS and parasitic file match after removing
only their timestamps.

The GitHub build artifact still had electrical warnings. A passing precheck alone
does not establish that all signals switch within library limits. The
Day 10 results below are local. A clean GitHub build and Tiny Tapeout
precheck of this revision remain to be done.

## What caused the warnings

The [three-corner comparison](../reports/day10_electrical.json) counts pins
for each check. Several pins can share a net, and the same net can fail at
multiple corners. Mapping the failing pins back to the routed DEF gave
[97 distinct signal nets](../tools/electrical_targets.json).

- **Slew** measures the time it takes a signal to change logic level. At the
  slow corner, 65 SRAM inputs exceeded the 0.5952 ns transition limit.
  Two write-mask nets each drove 16 pins and accounted for 32 of those failures.
- **Capacitance** includes wire and load capacitance. Thirteen SRAM read-data
  outputs exceeded their 0.064 pF limit. A nearby buffer lets the SRAM drive
  a shorter segment while the buffer drives the rest.
- **Fanout** counts loads. The active library limit on these drivers was eight.
  Of 32 overloaded drivers, 29 exceeded eight only after counting the antenna
  diodes. The worst had eight functional sinks plus 12 diodes. Splitting a net
  changes which wires the diodes protect, so every reroute needs another antenna check.

## How the trials differed

Both trials started with the same nine-delay [Day 9 checkpoint](Day9.md).
Both added one delay cell on each of the eleven sampled inputs with less
than 100 ps of fast-corner hold slack. These are CS, SCK, MOSI and the eight
GPIO inputs. The clock, reset and enable received no extra delay on Day 10.

| Route | New cells relative to Day 9 | Result |
| --- | --- | --- |
| [SRAM trial](../reports/day10_sram.json) | 50 buffers and 11 delays | Cleared SRAM input slew. Three other SRAM outputs exceeded capacitance. Slow corner still had 86 slew, 16 capacitance and 30 fanout failures. |
| First pass on all 97 nets | 131 buffers and 11 delays | Reached zero router violations. Nine nets with ten pins failed antenna checks. Four distinct pins still failed electrical limits before fill. |
| [Selected route](../reports/day10_physical.json) | 136 buffers, 11 delays and 10 diodes in total | Five additional buffers and ten protection diodes cleared the remaining electrical and antenna failures. |

The [repair tool](../tools/replay_electrical.py) splits loads along the longest
axis into groups of at most eight and reserves free placement sites. It
accounts for the mirrored lower bank and the upper bank's different pin
orientation. The second pass separates a distant load before adding
protection. The checker compares every parsed signal terminal against
the intended edits, including the diode on each moved sink.

## Measured results after fill

| Corner | Slew failures | Capacitance failures | Fanout failures | Day 9 → Day 10 hold (ns) | Day 10 setup (ns) |
| --- | ---: | ---: | ---: | ---: | ---: |
| Fast | 17 → 0 | 27 → 0 | 32 → 0 | 0.008317 → 0.090552 | 28.033978 |
| Typical | 27 → 0 | 27 → 0 | 32 → 0 | 0.227743 → 0.281365 | 27.211084 |
| Slow | 151 → 0 | 26 → 0 | 32 → 0 | 0.597676 → 0.597535 | 25.731626 |

The fast-corner MOSI path improved to 246.226 ps. The tightest hold path
now runs between two registers. The slow-corner hold slack declined by
0.141 ps and remains positive. No setup or hold violations were reported.
All three corners use nominal extracted interconnect. The fast SRAM model
at −55 °C is a proxy for the −40 °C standard-cell corner. This does not
verify metastability, board timing or a maximum silicon clock frequency.

Detailed routing used 1,724,818 µm of wire and 167,312 vias, up 6,295 µm
and 2,675 vias from Day 9. The final pass went from 549 to 172 to 144 to
zero routing violations. Antenna checks finished with zero violating nets
and pins. OpenROAD still reports seven unsupported enclosure warnings
per detailed route.

- The [selected gate simulation](../reports/day10_gates.json) and
  [SRAM trial](../reports/day10_sram_gates.json) each passed 4,562,125 ns of
  external-pin testing. The test uses both SRAMs and checks simultaneous
  execution, isolation, readback and disable recovery. It uses functional
  models without SDF delays.
- Netgen reported a unique match with zero LVS errors. All 96 Magic overlap
  fragments matched the same 34 SRAM abstract obstruction boxes as Day 9.
  Static power analysis found connected VPWR and VGND using the verified
  analysis-only SRAM model. Worst estimated drops were 0.121152 mV and
  0.110777 mV respectively, with default source locations at the typical corner.
- The standalone KLayout main minimum-rule deck found zero markers in
  71 categories. The separate density deck flagged Metal2 (14.55%),
  Metal3 (21.11%) and Metal4 (20.02%) against a 35% minimum and
  TopMetal1 (0%) against 25%. Shuttle fill handling remains open.
  The design uses Metal2 through Metal4 for signal routing. Do not add
  project-level TopMetal1 fill without verifying shuttle rules.

The abstract antenna-property check warns about five input pins with no
gate information. The [wrapper](../src/project.v) leaves `ui_in[7:3]` unused,
and each of those five DEF nets has only its top-level pin. The flow
also skips the optional long-wire threshold check. Neither the minimum
decks nor the local routing checks establish full foundry signoff.

## Reproduction and safeguards

The [LibreLane step](../librelane_plugin_input_hold.py) compares the post-hold
ODB, DEF and both netlists with the measured checkpoint. If any input
differs, it identifies the changed file, skips the fixed edits and records
`project__electrical_repair__applied = 0`. Changes to the floorplan or RTL
will require a new measurement. A recognized input must pass the routing,
antenna, connectivity and final file checks or the step fails.

For the local integration test, all three incremental global routes ran again.
The detailed-route inputs matched the actual experiments byte for byte for
ODB and DEF, with only input file locations normalized in the Tcl comparison.
The test reused the measured detailed routes and checked the four resulting
views. The [replay record](../reports/day10_physical.json) includes the hashes.
The next GitHub run should show `project__electrical_repair__applied = 1`,
the selected wire and via totals, and zero electrical counts at each corner.

Run the offline regression from the repository root with Python 3.11 or newer.
The local run passed 110 tests, including changed-layout rejection, split-load
limits, moved diode connections, report consistency and failed antenna checks.

```sh
python3 -m unittest discover -s tests
```

For the measured checkpoint replay, use the pinned LibreLane container
and PDK from [Day 9](Day9.md). Set `runs` to the retained run directory and
`PDK_ROOT` to the directory containing `ihp-sg13cmos5l`. The original
checkpoints and raw EDA logs stay in the ignored local work area.

```sh
python3 tools/replay_electrical.py \
  "$runs/day9hold/01-project-inputholdrepair" "$runs/day9verified" \
  "$PDK_ROOT/ihp-sg13cmos5l" "$PWD/reports/local/day10-repeat"
```

Use a fresh output directory. Add `--sram-only` to reproduce the smaller
trial. Resume the same merged Day 9 flow at `Odb.RemoveRoutingObstructions`
with the resulting `state.json`. This re-runs fill, extraction, timing,
power analysis, stream-out and LVS. Run the separate KLayout commands in
[Day 9](Day9.md) on the new GDS. For the measured full run the comparison
and gate-test commands were as follows.

```sh
python3 tools/compare_electrical.py "$runs/day9verified" "$runs/day10full" \
  --output reports/day10_electrical.json
python3 tools/run_routed_gates.py "$runs/day10full" --pdk-root "$PDK_ROOT" \
  --icarus-prefix reports/local/day7-audit/iverilog13/usr --output reports/day10_gates.json
```

AI assisted the investigation, tooling, tests and documentation. OpenROAD,
OpenSTA, Icarus, cocotb, KLayout, Magic and Netgen generated the evidence.
