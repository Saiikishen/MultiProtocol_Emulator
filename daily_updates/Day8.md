# Day 8 · Reducing routing demand in the SPI host

19 December 2026 · 8×4 CMOS5L · 50 ns system clock

**Global routing passed locally.** Detailed routing and final verification remain open.

## What changed

Day 7 could place both processors and both 512×32 SRAMs, but global routing
ran out of tracks in one part of the chip. Global routing chooses corridors
for nets. Detailed routing must still find legal metal shapes and vias in
those corridors. The two checks measure different things.

![Day 7 congestion by location](../reports/day8_congestion.svg)

The [reference replay](../reports/day8_congestion.json) matched the
[Day 7 run](https://github.com/Saiikishen/MultiProtocol_Emulator/actions/runs/49122704203)
at 362 overflow units and 2,393,143 µm estimated wire length. **360 of 362**
units lie between x = 900 and 1100 µm. All 357 markers indicate horizontal
demand. The separate layer report assigns 343 excess units to Metal3, 17
to Metal4 and two to Metal2. Individual markers do not identify a layer.

The [reset audit](../reports/day8_reset.json) found 2,154 loads on the reset
release signal immediately after synthesis. By the end of hold repair,
OpenROAD had distributed that load through 378 buffers with maximum branch
fanout eight. None of the 2,245 hold cells was in that distribution tree.
One sits between the two reset synchronizer stages. Many others follow
host data registers, including 344 on request bytes and 256 on read payload
outputs. That made the SPI buffers worth investigating. The reset and clock
constraints are unchanged.

The host accepts one transaction at a time. [The SPI link](../src/mpe_spi_link.v)
now owns the only 43-byte request register. The controller keeps length,
sequence and framing metadata and reads bytes from the link until the
response is fetched. The link ignores a new CS assertion on the exact edge
that consumes a previous request or response pulse. A standalone producer
must honor the [new internal lifetime rule](../docs/host-rtl.md). Hosts still
need the [eight-clock CS gap](../docs/spi-link.md).

[READ_DATA](../src/mpe_host_controller.v) fills the response payload in place,
one 16-bit word per acknowledgment. Clearing the register at the start of
a read ensures that short replies have zero padding. An error discards the
partial payload. The existing finish cycle includes the last word in the
CRC. READY stays low until the response is complete. Fixed byte and word
slots replace variable part-select writes in the affected paths.

## Measured cost

| Measurement | Day 7 | Day 8 selected placement |
| --- | ---: | ---: |
| Local Yosys/ABC mapped flip-flops | 2,156 | 1,556 |
| Local mapped standard cells | 17,355 | 15,499 |
| Local mapped logic area | 261,338.58 µm² | 223,753.74 µm² |
| Full die occupied by local mapped logic and SRAM outlines | 34.34% | 31.27% |
| LibreLane synthesis cell area | 266,657.49 µm² | 239,994.13 µm² |
| LibreLane hold buffers after clock-tree synthesis | 2,245 | 1,608 |
| LibreLane core utilization after hold repair | 40.02% | 36.76% |

The [Day 7](../reports/day7_area_screen.json) and [Day 8](../reports/day8_area_screen.json)
local estimates use the same Yosys mapping method. The 344-bit packet copy
and 256-bit read buffer account for the 600 fewer flip-flops. Mapped logic
area fell 14.38%. The independent LibreLane run used its own mapping and
reported a 10.00% synthesis area reduction. Neither estimate includes future
mailboxes or the timing monitor.

## Routing trials

All trials keep Metal2–Metal4, both right-edge SRAMs, the same I/O constraints
and a strict zero-overflow requirement. A smaller reserve gives the global
router more capacity to plan with. It does not add physical tracks.

| RTL and placement | Routing reserve | Overflow | Estimated wire length |
| --- | ---: | ---: | ---: |
| Day 7, 60% target, reference | 30% | 362 | 2,393,143 µm |
| Day 7, same placement | 27% | 61 | 2,252,829 µm |
| Day 7, same placement | 24% | 0 | 2,081,563 µm |
| Day 7, same placement | 18% | 0 | 2,008,036 µm |
| Day 7, rebuilt with a 48% placement target | 30% | 6 | 2,457,921 µm |
| Day 8, 60% target | 30% | 4,903 | 2,517,559 µm |
| Day 8, 60% target | 24% | 1,787 | 2,391,667 µm |
| Day 8, 48% target | 30% | 3,160 | 2,729,563 µm |
| Day 8, 48% target | 24% | 483 | 2,497,737 µm |
| Day 8, 48% target | 18% | 51 | 2,335,845 µm |
| Day 8, 48% target | 12% | 0 | 2,205,878 µm |
| Day 8, 50% target with SRAM gap reserved | 30% | 74 | 2,374,740 µm |
| **Day 8, 50% target with SRAM gap reserved** | **24%** | **0** | **2,142,864 µm** |
| Day 8, same gap, alternate reserve | 18% | 0 | 2,050,588 µm |

**The smaller host alone made congestion worse.** At the original placement
target and a 24% reserve, 1,365 of the 1,787 excess units fell in bins
starting at x ≥ 1300 µm, around the SRAMs. This led to the change in
[src/config.json](../src/config.json). A soft placement obstruction covers
x = 1304.64–1721.28 µm and y = 195.12–514.08 µm, exactly the gap between
the two SRAMs. It discourages initial cell placement there while leaving
routing and later buffer insertion available. Update that rectangle if
either bank moves.

At the original 30% reserve, the new floorplan and host cut overflow from
362 to 74, a 79.6% reduction. The selected placement uses a 50% density
target and reserves 24% of routing capacity. It leaves more planning
margin than the 12% trial, with a shorter estimated route. Both placements keep the strict congestion check. Day 7
also reached zero overflow at 24%, so these trials do not establish a
routing advantage from the RTL change alone.

The selected run reached **zero overflow on each of Metal2, Metal3 and
Metal4**, with 20,599 routed nets. Antenna repair inserted 139 diodes.
The next antenna check reported zero affected nets and pins, down from
81 nets and 89 pins. The final antenna check must use detailed routes.
Two short exploratory detailed-routing runs on other placements were
stopped when this candidate advanced. Neither produced a final count.

**Day 8 checkpoint** · The selected local run reached detailed routing.
It warned about unsupported LEF58 enclosure rules without CUTCLASS.
The required geometric verification remains open. Do not infer a passing
GDS build, precheck, routed gate test or signoff from this checkpoint.

## Power and timing

The 212 initial power-grid warnings occurred during PDN generation, before
the [Tiny Tapeout stripe extension](../librelane_plugin_sram_pdn.py). On the
database immediately after that step, OpenROAD's floorplanning check passed
VGND but **failed VPWR** with 34 Metal4 warnings.

[KLayout geometry results](../reports/day8_sram_stripes.json) account for all
34 warnings. Each bank has 17 bridges where VPWR connects VDD! to VDDARRAY!.
The flagged shapes match the overlaps with LEF obstructions exactly. The
bridges overlap no existing Metal4 or Via3 in the SRAM GDS, and no VPWR
stripe touches VSS!. This checks the local macro geometry only. The full
routed design still needs supply continuity, voltage drop, DRC and LVS checks.

The early slow-corner estimate had **−5.17 ns setup slack**. After placement,
clock-tree synthesis and hold repair, the selected placement measured
+27.66 ns setup and +0.257 ns hold at the typical corner. After global
routing and antenna repair, that corner showed +27.61 ns setup and +0.164 ns
hold.
These estimates refer to different stages and corners. Only the typical
corner was freshly measured by this mid-flow timing step. The fast SRAM
library uses −55 °C as a proxy for the −40 °C standard cells. Require
post-route extracted timing at all corners before claiming 20 MHz.

## Regression results

- [Serial host](../reports/day8_host.json) passed 21 scenarios and 19,738 checks.
  Fault injection passed seven scenarios and 924 checks. New coverage includes
  adjacent CS windows, interrupted fetches at every read length, and a
  partial read followed by an error and a clean retry.
- The core regression passed 369 scenarios, 200,827 edges and 602,481 checks.
  The memory regression passed 10 scenarios and 16,209 checks.
- The wrapper pin test passed on RTL and on the local mapped netlist with
  the SRAM functional models. The mapped test uses no extracted delays.
  The wrapper lint and structural checks retained both SRAMs. LibreLane's
  separate lint step still emitted 139 warnings, including model timescales
  and controller blocking assignments.
- All 88 Python tests passed, including regression tests for interpreting
  the congestion, reset and replay inputs.

## Repeat the checks

Start with the [Day 7 Linux prerequisites and gate simulation procedure](Day7.md#reproduce-the-checks).
Run these commands from the repository root. Remove `--offline` and omit
`OFFLINE=yes` when initially populating the pinned model and library caches.

```sh
OFFLINE=yes bash tools/run_baseline.sh
python3 -m unittest discover -s tests
python3 tools/run_memory_rtl.py --offline --output-dir reports/local/day8/memory
python3 tools/run_core_rtl.py --offline --output-dir reports/local/day8/core
python3 tools/run_host_rtl.py --offline --output-dir reports/local/day8/host
python3 tools/map_emulator.py --offline --output reports/local/day8/area_screen.json
```

To reproduce the **historical failure**, download the original `GDS_logs` ZIP
from [run 49122704203](https://github.com/Saiikishen/MultiProtocol_Emulator/actions/runs/49122704203).
Keep the ZIP intact. The replay checks the archive, timing libraries and
constraints against pinned hashes. The archive must still be available or
locally cached.

```sh
python3 tools/audit_reset.py GDS_logs.zip
python3 tools/replay_routing.py GDS_logs.zip
```

Run the printed Docker command inside `reports/local/day8-replay`. Expect
OpenROAD to exit nonzero with `GRT-0116`. Return to the repository root and
plot the report. The archived map used the Day 7 configuration. To compare
reserves on that database, use a separate replay directory for each trial
and change the wildcard adjustment in the copied Tcl.

```sh
git show 19c399c:src/config.json > reports/local/day8-replay/day7-config.json
python3 tools/plot_congestion.py reports/local/day8-replay/congestion.rpt \
  --config reports/local/day8-replay/day7-config.json \
  --log reports/local/day8-replay/route.log \
  --svg reports/local/day8-replay/map.svg --json reports/local/day8-replay/map.json
```

For the **current RTL**, use the [pinned GDS workflow](../.github/workflows/gds.yaml).
The selected local trial resumed at floorplanning from the same Day 8
synthesis and pre-placement timing outputs, using four OpenROAD threads.
It used the pinned LibreLane 3.1.0rc1 image, PDK revision,
8×4 DEF and Tiny Tapeout wrapper configuration. It ran outside GitHub
Actions. The [physical report](../reports/day8_physical.json) records the exact
inputs and the limits of these results.

For this checkout, the selected run writes to
`reports/local/day8/src/runs/day8gap/`. Inspect `flow.log` for the current
step and `33-openroad-detailedrouting/openroad-detailedrouting.log` for
the router's iteration counts. The files can lag while the process buffers
output. They stay local because the complete run contains large PDK and
intermediate design files.

To check the macro bridges, open the post-extension database in OpenROAD
and run `check_power_grid -floorplanning -net VPWR -error_file VPWR.rpt`.
Also check `VGND` separately. Set `DEF` to the matching post-extension DEF
and `SRAM_DIR` to `ihp-sg13cmos5l/libs.ref/sg13cmos5l_sram` in the pinned PDK.
The following command compares the reported boxes to the macro geometry.

```sh
klayout -b -r tools/check_sram_stripes.py -rd design_def="$DEF" \
  -rd vpwr_rpt=VPWR.rpt -rd sram_dir="$SRAM_DIR" \
  -rd out=reports/local/day8/stripes.json
```

AI assisted the RTL changes, physical experiments and diagnostic code.
The serial driver, independent model, fault injection, vendor SRAM models,
KLayout geometry comparison and actual physical runs provide separate checks.
