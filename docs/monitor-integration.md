# Timing monitor in the dual-core emulator

[Day 18](../daily_updates/Day18.md) connects the [rules and record](timing-monitor.md)
to the shared inputs in [mpe_system](../src/mpe_system.v). The dedicated
[SPI commands](host-interface.md#timing-monitor-commands) select the lanes,
set limits, arm the monitor, fetch the first violation and acknowledge it.
Neither core runs a sampling loop. The monitor has no path to the GPIO drivers,
instruction control, mailbox requests or SRAM ports. It uses no additional pins.

[Day 19](../daily_updates/Day19.md) extends the pin comparisons to duplex
UART and all four GPIO SPI modes. It also checks the exact I2C stretch
limit and a missing SCL rise. The original I2C run below remains the
first case. See the [cross-check instructions](../test/README.md#compare-monitor-observations-across-rtl-and-gates)
to compare the ten armed and disarmed pairs across RTL and routed gates.

## Which clock edge is recorded?

Both cores and the monitor read the **same pre-edge value of `pin_sync`**.
For a raw byte stable before rising edge `n`, the digital pipeline is as follows.

| Rising edge | Action |
| --- | --- |
| `n` | The first GPIO sampling register captures the raw byte. |
| `n + 1` | The second register publishes the synchronized byte after the edge. |
| `n + 2` | Both cores and the monitor consume the byte. A deciding sample can fill the record immediately. |

The additional delay between deciding and recording is **zero ticks**.
An output that changes just after tick `t` first reaches the input registers
at `t + 1`, so the corresponding decision is at `t + 3`. The saved timestamp
is the shared count before the decision edge increments it. The PCs, phases,
running flags and FIFO counts also describe state before that edge commits.
The [cycle model](../emulator/model.py) takes an already synchronized byte.
External transitions near an edge can shift the observed sample, and short
pulses can escape detection. See [reset and CDC](reset-and-cdc.md).

## Checking alignment and isolation

The [trace generator](../tools/monitor_traces.py) specifies raw bytes, literal
settings and expected events from chosen edge spacings. It does not call
the detector or the host codec. The [SPI bench](../test/host/monitor_checks.vh)
loads each configuration, arms the monitor and drives either at the falling
edge or 1 ps before the rising edge. It shifts the expected sample through
two registers, counts time from reset release, checks the live decisions and
109 saved bits on every tick and reads all 24 response bytes over SPI.
The [Python client test](../tests/test_monitor_host.py) checks the same
answers with the trace origin at tick zero.

* In 30 traces and 131,416 raw samples, 15 traces stayed clear. The other
  15 produced 17 deciding edges. Two later violations left the first record intact.
  Moving the first expected decision one tick early made the bench fail.
* WIDTH and WINDOW include both limits and samples one tick outside them.
  MISSING covers an early, exact, late or absent response, including a
  zero deadline. At 65,535 ticks all three enabled rules accept the tie.
  A 65,539-tick interval reads back as the saturation value 65,536.
* The I2C traces separate data changes from START, repeated START, STOP and
  an SDA transition coincident with SCL rising. Other traces vary lane and
  polarity, tag the sample with GPIO 7 and distinguish simultaneous causes.
* With both programs waiting on GPIO 7, `0xd5` releases both WAITs on the
  WIDTH + MISSING edge. The readback has mask `101` in binary, WIDTH as
  the primary rule, interval 1, PCs 3 and 2 and queue depths 2 and 1.
  After both reads the live depths are 1 and 0. A second WIDTH hit on
  the monitor ACK edge replaces the old record. The remaining core
  snapshot survives both monitor acknowledgments.
* Invalid fields and a damaged request CRC leave settings intact. After a
  short SPI fetch, replay returns the original empty response even when a
  violation has since arrived. A fresh read sees that violation.

### Pin-only I2C experiment

The [wrapper test](../test/test.py) loads the [controller](i2c-controller.md)
through SPI. With GPIO 0 as SCL and GPIO 1 as SDA, the configuration payload is
`08 0f 64 00 82 00 00 00 63 00 63 01`. The target holds the fifth low phase
for 37 additional ticks. The register read from address `0x50`, pointer `0x23`,
returns `a5 5a`. The disarmed and armed runs match across 11,320 samples of
output data, enables and resolved inputs, including the interval after STOP.

The disarmed slot stays empty. In the armed run, SCL rises after tick
326,497. The low lasted 137 ticks, above the allowed 100–130. The following
payload was identical in RTL, mapped and [post-fill functional
simulation](../reports/day18_routed_gates.json).

```text
01 01 01 fd  89 00 00 00  64 fb 04 00  4d 00 00 00
00 00 00 00  04 01 00 03
```

It reports WIDTH alone, synchronized pins `fd`, interval 137 and timestamp
326,500. Core 0 is waiting at PC 77, core 1 is stopped and both queues are
empty. The monitor is configured and armed. ACK clears the slot and preserves
both live flags. This timestamp includes the wrapper's SPI traffic. The
[standalone replay](timing-monitor.md) starts its counter at a different point.

## Mapped cost

The [matched maps](../reports/day18_area.json) use the same wrapper, die,
Yosys/ABC settings, typical CMOS5L library, cell exclusions and two SRAM
macros. The difference includes the new SPI commands and changes to logic
mapping throughout the chip.

The [Day 12 estimate](../reports/day12_area.json) and the Day 17 rerun
match for every mapped cell type. Both already include the two core
snapshots and mailboxes. The [first dual-core estimate](../reports/day7_area_screen.json)
used 34.3420% of the die including SRAMs. The current map is 0.7096
percentage points higher after changes to the host buffers, cores and
diagnostics. The table isolates the change since Day 17. A separate
single-core build and a dual-core build without snapshots are still needed
to measure the full cost of coordination and diagnostics.

| Quantity | Day 17 at `b42f20c` | Day 18 | Change |
| --- | ---: | ---: | ---: |
| Standard cells | 18,034 | 19,226 | +1,192 |
| Flip-flops | 1,635 | 1,891 | +256 |
| Standard-cell area in µm² | 247,423.8690 | 270,032.4648 | +9.1376% |
| SRAM outline area in µm² | 159,439.7952 | 159,439.7952 | 0 |
| Cells and SRAMs as a share of die | 33.2064% | 35.0516% | +1.8452 points |

The [mapper](../tools/run_monitor_area.py) checks both 128-bit register
files, 93 configuration and arm bits, 50 counter bits, the six shared buses
and connectivity from all 109 record bits to SPI response registers.
The longest register-to-register path spans 27 mapped gates in both versions.
The longest paths to the record span 18 gates from any register and 13 from
synchronized GPIO. These structural counts exclude delay and wire loading.

## Timing at the 50 ns target

The [routed build](../reports/day18_gds_repair.json) passes setup and
hold at all three measured corners. Its smallest hold margin is **81.288 ps**
across the chip and **177.564 ps** at the monitor record. The initial
screen below shows why buffering and routing matter.

### Initial area maps

The [OpenSTA screen](../reports/day18_timing.json) found **violations**.
The table gives worst maximum and minimum path slack in ns. Negative slack
fails the corresponding check. The record columns cover its 109 data inputs.

| Corner | Day 17 max | Day 17 min | Day 18 max | Day 18 min | Record max | Record min |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| Typical | +0.696 | −0.549 | −5.268 | −0.547 | +42.771 | +0.028 |
| Fast | +14.897 | −0.474 | +11.121 | −0.472 | +44.966 | −0.059 |
| Slow | −18.097 | −0.699 | −26.944 | −0.698 | +38.937 | +0.174 |

The worst maximum path starts at the synchronized reset release and ends
at MISO. Its unbuffered reset net drives 1,894 loads, up from 1,638.
The slow corner also has −7.362 ns recovery slack. Such heavy loads
extrapolate cell delay beyond realistic buffered operation. The worst
minimum path ends at an SRAM address pin in both variants. At the fast
corner the record has −59.243 ps hold slack on hit feedback and −6.747 ps
from synchronized GPIO.

The screen uses [the project SDC](../src/mpe.sdc), an ideal clock and
pre-placement netlists without extracted interconnect. The full physical
flow below uses its own synthesis strategy. Compare the stages within
that flow to measure the effect of physical implementation.

### Placement, clock tree and routing

The LibreLane 3.1.0rc1 run started with −14.703 ns setup slack and
−0.713 ns hold slack at the slow corner. The longest path drove READY
through reset release. Buffering reduced the reset driver's direct load
from 1,890 pins to three. The post-placement repair inserted 2,015
buffers across 1,719 nets. After
clock-tree synthesis the typical corner still had 105 hold violations.
OpenROAD added 2,083 hold buffers, bringing typical hold slack to
+0.266 ns before routing.

Reserving 24% of global routing capacity left 17 overflow units on
Metal3. Reducing the reserve to 18% removed the overflow on the same
placement. A fresh placement with the new reserve also passed on all
layers, with estimated wire length dropping from 2,654,467 to
2,395,396 µm. The [configuration](../src/config.json) fixes OpenROAD
at four threads and keeps the zero-overflow requirement.

The first extraction with input protection passed setup and hold but
identified 65 signal nets and four clock branches with electrical
violations. The [repair](../tools/replay_electrical.py) splits each
16-load clock branch into two groups of eight at the same added depth.
Each new clock net keeps its CLOCK designation. The first pass left two
SRAM outputs above the 0.064 pF limit. A second pass added repeaters on
bank 0 bit 28 and bank 1 bit 30, and protected three antenna sites.

The complete repair uses 80 buffers, three antenna diodes and the existing
input delays. The [placement-specific plan](../tools/monitor_electrical_targets.json)
is selected only when all four checkpoint views match. Every moved
connection, clock designation and final layout digest is checked.

### Extracted results

The [Day 27 replay](timing-constraints.md) checks the current SDC against
this layout, including both SRAM interfaces, asynchronous controls and
active I/O. The [warning review](timing-warnings.md) explains the clock
heading and the unannotated drivers.

These values use the post-fill netlist, propagated clock, nominal RC
parasitics and unchanged 50 ns budget. All values are worst slack in ns.

| Corner | Chip setup | Chip hold | Record setup | Record hold | GPIO to record hold |
| --- | ---: | ---: | ---: | ---: | ---: |
| Typical | +27.0951 | +0.2781 | +43.6361 | +0.3883 | +1.0617 |
| Fast | +27.9611 | +0.0813 | +45.7815 | +0.1776 | +0.6137 |
| Slow | +25.5309 | +0.5941 | +40.0227 | +0.7691 | +1.9212 |

The [record check](../tools/monitor_routed_timing.py) requires all 109
data endpoints in both min and max reports, all eight synchronized launch
registers and a clean annotation check for active drivers. Its whole-chip
slack agrees with LibreLane. Each corner has zero slew, capacitance and
fanout violations. The router and antenna checker also report zero
violations. The fast corner pairs −40 °C standard cells with a −55 °C
SRAM proxy. Board timing, other RC corners and the official Tiny Tapeout
checks remain outside these local results.

### Layout verification

Netgen found a unique match between the extracted layout and powered
netlist, with 25,820 devices, 25,782 nets and zero LVS errors. This
compares connectivity at the cell level. The five unused inputs are
`ui_in[3]` through `ui_in[7]`.

Magic flagged 96 Metal4 overlap fragments at the SRAMs. The
[geometry check](../tools/collect_day9.py) matched their union exactly
to the 34 verified supply crossings, with no extra or missing area.
Both supply rails passed connectivity with the project’s analysis-only
SRAM model and default voltage source locations. The GDS is unchanged
by that model. The router skipped seven enclosure rules lacking a
`CUTCLASS`. The local flow did not run full GDS design-rule checks.

## Reproduce locally

Use a checkout containing the Day 17 commit, Python 3.11 or later, the
[test dependencies](../test/requirements.txt), Icarus, Verilator, Yosys
and OpenSTA. Use a clean build directory for each simulation. From the
repository root run the following commands.

```sh
python3 -m unittest discover -s tests
python3 tools/run_timing_rules.py
python3 tools/run_host_rtl.py
python3 tools/run_core_rtl.py
python3 tools/run_memory_rtl.py
for name in mailbox snapshot monitor_record; do
    yosys -s "test/core/${name}_formal.ys" || exit 1
done
make -C test lint
make -C test PWD=.
python3 -m cocotb_tools.check_results test/results.xml
python3 tools/run_monitor_area.py
```

The first simulation and map runs fetch pinned model and library inputs.
Use `--offline` for the host, core, memory and area runners with populated
caches, and `OFFLINE=yes` for Make. The mapper stages both source lists
without switching branches. To run the [timing script](../tools/monitor_timing.tcl),
set `STDCELL_LIB_DIR` and `SRAM_LIB_DIR` to the directories containing
the six Liberty files listed in the timing report. Both default to
`reports/local/day8`. Run all six combinations.

```sh
for variant in day17 integrated; do
    for corner in typ fast slow; do
        MAP_VARIANT="$variant" MAP_CORNER="$corner" \
            sta -no_init -exit tools/monitor_timing.tcl || exit 1
    done
done
```

Check slack explicitly. Finishing the script only means the reports ran.
For mapped pin simulation, use Icarus 13 and a CMOS5L PDK under
`$PDK_ROOT/ihp-sg13cmos5l`. In a clean checkout with no local submission
netlist, supply the mapper output as `test/gate_level_netlist.v`. The
following commands use a symbolic link and fail if that filename exists.

```sh
mapped=reports/local/monitor-area/integrated/reports/local/day7-audit/gate_level_netlist.v
test -f "$mapped" && ln -s "../$mapped" test/gate_level_netlist.v || exit 1
make -C test PWD=. GATES=yes PDK_ROOT="$PDK_ROOT" || exit 1
python3 -m cocotb_tools.check_results test/results.xml
```

Use the [verification report](../reports/day18_verification.json) for tool
versions, checksums and test counts. Mapped and routed simulations use
functional cell models without SDF.

For the physical build, use the current Tiny Tapeout 8×4 template and
source list with the [pinned flow](../.github/workflows/gds.yaml). In
the LibreLane environment, run from the project root with the generated
`src/config_merged.json`, the project plugins and the CMOS5L PDK available.
Set `PDK_ROOT` to the directory containing `ihp-sg13cmos5l`.

```sh
librelane --manual-pdk --pdk-root "$PDK_ROOT" -p ihp-sg13cmos5l -j 4 \
    --run-tag monitor src/config_merged.json
python3 tools/monitor_routed_timing.py src/runs/monitor "$PDK_ROOT/ihp-sg13cmos5l"
python3 tools/run_routed_gates.py src/runs/monitor --pdk-root "$PDK_ROOT"
```

The last command uses the cocotb environment with Icarus 13. The local
build replayed the repair from the original detailed-route checkpoint.
If a different build produces a different placement, use its own extracted
reports to derive a new repair. Keep the post-fill checker enabled.
