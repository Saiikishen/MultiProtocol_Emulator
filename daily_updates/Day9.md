# Day 9 · Post-route timing and SRAM supply checks

20 December 2026 · 8×4 CMOS5L · dual core · 50 ns clock

**The local repaired layout passed setup and hold at the three tested
corners. The smallest hold margin is 8.317 ps.** Electrical limits remain
open, and Tiny Tapeout has yet to run precheck on this version.

![KLayout rendering of the repaired dual-core layout, with two SRAM banks on the right](../reports/day9_layout.png)

## What finished overnight

The [Day 8](Day8.md) design advanced from a global route to a detailed
route. OpenROAD reported 1,718,411 µm of wire, 164,600 vias, zero final
routing violations and zero antenna violations. The [original routed
pin test](../reports/day9_gates.json) passed. Extraction then exposed nine
fast-corner and five typical-corner hold failures on paths from chip
inputs. No register-to-register hold failures were reported. The power
analysis stopped at 34 VPWR warnings. The [original run
report](../reports/day9_routed.json) preserves both the successes and failures.

## Why a short path matters

A delayed clock can reach the receiving register after new input data has
already arrived. The register needs the previous value to remain stable
through its hold interval. Lowering the clock frequency generally does
little for a same-edge hold check. The repair adds intentional delay to
the affected input paths and leaves [the original SDC](../src/mpe.sdc)
unchanged, including its zero minimum input delay.

The first experiment delayed seven data inputs and reset. That exposed
another early path through `ena`, which shares reset-release logic. The
final repair uses one `sg13cmos5l_dlygate4sd3_1` on each of these nine inputs.

| Input | Function in the repair |
| --- | --- |
| `uio_in[7,5,3,2,1,0]` | Six sampled GPIO input paths |
| `ui_in[0]` | Active-low serial chip select |
| `rst_n` and `ena` | Both sides of the asynchronous reset qualification logic |

[The repair step](../librelane_plugin_input_hold.py) finds unused sites near the
existing input delays after detailed routing, adds nine cells, and reroutes
the changed nets. The incremental router reported **47 → 40 → 40 → 0**
violations and no antenna violations. The result has 1,718,523 µm of wire
and 164,637 vias, an increase of 112 µm and 37 vias. Neither the processor
RTL nor its ISA changed.

## Timing after filler insertion and parasitic extraction

All slack values below are in nanoseconds. Positive slack means the tested
constraint was met.

| Corner | Original hold | Repaired hold | Repaired setup | Hold failures |
| --- | ---: | ---: | ---: | ---: |
| Fast | −0.196405 | +0.008317 | +28.008046 | 9 → 0 |
| Typical | −0.055735 | +0.227743 | +27.163204 | 5 → 0 |
| Slow | +0.229700 | +0.597676 | +25.641861 | 0 → 0 |

The tightest remaining path starts at `ui_in[2]` (host MOSI). A small change in routing
or cell delays could consume the remaining margin. All three analyses use
nominal extracted interconnect. The fast SRAM characterization is −55 °C
while the standard cells use −40 °C. These results apply to this placement
and timing model. They cannot establish metastability behavior, external
SPI timing or a guaranteed silicon frequency.

| Outstanding electrical limits | Fast | Typical | Slow |
| --- | ---: | ---: | ---: |
| Maximum capacitance | 27 | 27 | 26 |
| Maximum transition time | 17 | 27 | 151 |
| Maximum fanout | 32 | 32 | 32 |

A driver with too much load can switch more slowly than its characterized
range. Start with bank 1’s `A_DIN[18]` and `A_WEN`. At the slow corner, 65 of
151 transition violations are on SRAM pins. The worst fanout driver
`fanout673/X` has 20 loads against a limit of eight. The worst capacitance
driver `_26384_/X` sees 0.409 pF against 0.300 pF at the fast corner. Recheck the input timing after any buffering.
Counts in different corners may include the same pins.

## SRAM power and layout

The [power step](../librelane_plugin_sram_ir.py) first checks the unmodified
routed database. OpenROAD treats each crossing of the SRAM's abstract
Metal4 obstruction as a potential short. The 17 bridges per bank deliberately
join VDD! to VDDARRAY! on VPWR.

1. [KLayout checks](../tools/check_sram_stripes.py) compare each reported
   crossing with the SRAM LEF and actual GDS. The checker requires matching
   supply shapes, 19 stripes per supply per bank, clear bridge areas on
   Metal4 and Via3, and no overlap with the opposite supply.
2. Only the verified empty crossings are removed from the obstruction layer
   of a **temporary power-analysis LEF**. GDS, pin shapes, original PDK,
   router, extraction and LVS inputs stay unchanged.
3. The original database and the power model must both reproduce the same
   routed DEF byte for byte. This caught duplicate ordinary-net entries on
   the new cells. Marking VDD and VSS as special pins preserved the same
   connections and kept them solely under SPECIALNETS.
4. LibreLane uses the original extracted parasitics and runs its normal
   power analysis on that model. Both rails passed connectivity. The
   worst static drops were about 0.121 mV on VPWR and 0.111 mV on VGND.
   Default voltage source locations and typical-corner estimates limit
   how much this predicts about a packaged chip.

Netgen found a unique match between the extracted circuit and the powered
netlist, with zero LVS errors. Magic reported 96 Metal4 overlap fragments.
Their geometric union matches the same 34 SRAM warning boxes exactly.
The original abstract still triggers PSM and Magic warnings. The geometric
check explains those locations without changing the candidate GDS.

[Standalone KLayout checks](../reports/day9_drc.json) used the pinned
CMOS5L minimum rule set. The main deck reported zero markers across 71
categories. The separate block-level density deck reported four minimum-density
markers.

| Layer | Measured area coverage | Minimum in the standalone deck |
| --- | ---: | ---: |
| Metal2 | 14.50% | 35% |
| Metal3 | 20.95% | 35% |
| Metal4 | 20.11% | 35% |
| TopMetal1 | 0.00% | 25% |

The project routes signals through Metal4. The [pinned Tiny Tapeout
precheck](https://github.com/TinyTapeout/tt-support-tools/blob/a329b99ef7e38e8c7953c06e2a02fb94bf67dbdd/precheck/precheck.py#L157-L191)
invokes the CMOS5L main deck with different options. Its result cannot be
inferred from this standalone run. Confirm the shuttle’s metal-fill
procedure before modifying these layers.

The built-in LibreLane KLayout and Magic DRC
steps were disabled in the inherited configuration. These separate checks
cover the specified minimum decks. The full foundry deck and the official
Tiny Tapeout precheck remain separate release tasks.

## Verification and build scope

- The [repaired gate test](../reports/day9_eco_gates.json) ran the external SPI
  pin test for 4,562,125 simulated ns, with both SRAMs and the post-fill
  gate netlist. It checks simultaneous execution, memory readback, isolation
  and disable recovery. This is a functional simulation without SDF delays.
- [Initial repair measurements](../reports/day9_input_eco.json) describe the
  pre-fill experiment. [The final report](../reports/day9_eco.json) covers the
  downstream checks after correcting the supply attributes.
- [The replay record](../reports/day9_replay.json) compares the automatic repair
  with the exact four inputs used for downstream verification. The ODB,
  DEF, powered netlist and unpowered netlist all matched byte for byte.
  Removing one VPWR warning from a test report caused the geometry checker
  to reject the incomplete evidence.
- The wrapper pin simulation, lint and two-SRAM structure checks passed.
  All 99 Python tests passed.

The local runs used pinned LibreLane 3.1.0rc1 and the Day 8 CMOS5L PDK.
The repair was replayed from the original routed database. The downstream
flow resumed before fill, then ran extraction, timing, power and layout
verification. A fresh [GitHub Actions build](../.github/workflows/gds.yaml)
still needs to exercise both new steps together from RTL. The steps depend
on this floorplan, PDK views and input topology. Revalidate after any
implementation change.

## Reproducing the checks

Run from the repository root on Linux or WSL with the [Day 7 test
environment](Day7.md#reproduce-the-checks) active. The paths below refer to
the cached local runs. Set `PDK_ROOT` to the pinned version directory that
contains `ihp-sg13cmos5l`. The gate runner supports `--icarus-prefix` for
a relocatable Icarus 13 installation.

```sh
runs=reports/local/day8/src/runs
python3 -m unittest discover -s tests
OFFLINE=yes bash tools/run_baseline.sh
python3 tools/collect_routed.py "$runs/day8gap" \
  --baseline reports/day8_physical.json --output reports/local/day9-before.json
python3 tools/run_routed_gates.py "$runs/day9verified" --pdk-root "$PDK_ROOT" \
  --output reports/local/day9-gate.json
python3 tools/collect_day9.py "$runs/day9verified" \
  --eco reports/local/day8/day9-timing/nine --output reports/local/day9-after.json
```

To isolate the nine-cell repair, use the following command with the saved
Day 8 route. It verifies the source checkpoint and generates two Tcl scripts
in a fresh directory. Run the printed OpenROAD commands inside that directory
using the image pinned in the repair report. The standalone scripts stop
before fill, extraction, rail checks and LVS.

```sh
python3 tools/replay_input_eco.py "$runs/day8gap" \
  "$PDK_ROOT/ihp-sg13cmos5l" reports/local/day9-replay
```

The local GDS is under `$runs/day9verified/final/gds/`. With KLayout from
the pinned LibreLane image on PATH, run the two minimum decks separately.
Review the marker counts in both result databases even if the process
exits successfully.

```sh
deck="$PDK_ROOT/ihp-sg13cmos5l/libs.tech/klayout/tech/drc"
top=tt_um_saiikishen_mpe
for rules in ihp-sg13cmos5l.drc rule_decks/density.drc; do
  name=$(basename "$rules" .drc)
  klayout -b -r "$deck/$rules" -rd input="$PWD/$runs/day9verified/final/gds/$top.gds" \
    -rd topcell="$top" -rd report="$PWD/reports/local/$name.lyrdb" \
    -rd log="$PWD/reports/local/$name.log" -rd threads=2 -rd run_mode=deep \
    -rd precheck_drc=true -rd disable_extra_rules=true -rd no_offgrid=true \
    -rd no_angle=true -rd density=true -rd density_sanity=false
done
```

AI assisted the diagnosis, repair scripts, tests and report generation.
Independent checks use OpenROAD, OpenSTA, KLayout, Magic, Netgen and the
existing external-pin cocotb test. The build artifacts stay in the ignored
local run directory. The repository contains the evidence and reproduction
tools.
