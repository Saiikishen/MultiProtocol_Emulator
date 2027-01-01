# Clock, I/O and SRAM timing at 20 MHz

The [Day 27 replay](../reports/day27_routed_timing.json) applied the
[current SDC](../src/mpe.sdc) to the [Day 18 post-fill design](../reports/day18_gds_repair.json).
All three combinations passed at 50 ns. The smallest hold margin was
**81.3 ps** on the fast register path from `_38343_` to `_39944_`.
The smallest setup margin was **25.531 ns** from `ena` to `uio_oe[3]`
at the slow corner. Both path IDs and margins belong to this layout.

## What the constraints mean

| Setting | Applied assumption |
| --- | --- |
| System clock | [Project metadata](../info.yaml) requests 20 MHz. [LibreLane](../src/config.json) uses 50 ns on `clk` with clock tree synthesis enabled. The same SDC serves placement, routing and signoff. Early ideal-clock runs use the explicit ideal switch. The replay requires a single propagated clock sourced at the physical port. |
| External inputs | `ena`, `rst_n`, `ui_in[7:0]` and `uio_in[7:0]` have 0 ns minimum and 10 ns maximum delay from the reference edge. The input driver model is `sg13cmos5l_buf_4/X` on all inputs, including `clk`. |
| External outputs | All 24 data and enable bits reserve 10 ns for external setup and 0 ns for external hold. Each drives 0.006 pF (6 fF). The replay verifies ns and pF units. |
| Margins | Clock uncertainty is 0.25 ns, clock transition is 0.15 ns and early/late derates are 0.95/1.05. Maximum fanout is 10. The placement and global routing hold repair targets are 0.10 and 0.05 ns respectively. The final timing check requires nonnegative slack. |
| Exceptions | No false paths, multicycle paths or asynchronous clock groups. SPI SCK enters as sampled data. Raw CS also gates MISO. Both reset sources release the synchronizer and gate the outputs. |

The [wrapper](../src/project.v) leaves `ui_in[7:3]` unused and drives
`uo_out[7:2]` low. They still receive the port constraints. The
[warning review](timing-warnings.md) accounts for the five unused inputs
and 25 unloaded clock-tree outputs that lack parasitics. It also explains
the misleading virtual-clock label in the flow report.

## Corner mapping and measured slack

OpenSTA 3.1.0 uses the same nominal routed parasitics for each row.
The three libraries in each row are the standard cell, I/O and SRAM views.
All slacks are in ns. The last column gives the worst minimum pulse width
slack across the design.

| Process | Logic | I/O core and pad | SRAM | Setup | Hold | Pulse width |
| --- | --- | --- | --- | ---: | ---: | ---: |
| Typical | 1.20 V, 25 °C | 1.20 / 3.3 V, 25 °C | 1.20 V, 25 °C | 27.095068 | 0.278142 | 24.763254 |
| Slow | 1.08 V, 125 °C | 1.08 / 3.0 V, 125 °C | 1.08 V, 125 °C | 25.530859 | 0.594110 | 24.561974 |
| Fast | 1.32 V, −40 °C | 1.32 / 3.6 V, −40 °C | 1.32 V, **−55 °C** | 27.961147 | 0.081288 | 24.855368 |

The fast SRAM view is a proxy. Its temperature differs from the logic
temperature by 15 °C. We have no measured bound on the error this
introduces. The I/O library labels describe the loaded views. The tile
boundary load excludes the complete pad, package and board path.

## Coverage of the live interfaces

Each corner must supply **252 maximum and 252 minimum path results**.
Each row counts the selected pins for one query class. A single physical
path can contribute to multiple classes. The last two columns show the
least slack across all corners for that class, in ns.

| Query | Pins per check | Max delay slack | Min delay slack |
| --- | ---: | ---: | ---: |
| SPI and GPIO to first sampling registers | 11 | 36.838223 | 0.265588 |
| Reset and enable to asynchronous pins, recovery and removal | 2 | 38.189880 | 0.122625 |
| Enable to each active output | 18 | 25.530859 | 0.950126 |
| Reset to each active output | 18 | 25.542004 | 0.945820 |
| Raw CS to MISO | 1 | 26.497126 | 0.831311 |
| Register launches to active outputs | 18 | 30.240374 | 0.705525 |
| Bank 0 inputs | 60 | 32.879704 | 0.355395 |
| Bank 1 inputs | 60 | 34.282635 | 0.373672 |
| Bank 0 read data launches | 32 | 30.536068 | 2.051312 |
| Bank 1 read data launches | 32 | 31.010147 | 2.205387 |

Both [memory adapters](../src/mpe_core_memory.v) use the rising edge
of `A_CLK`. Liberty supplies the macro setup, hold, clock-to-output and
pulse width checks. Each bank has nine address bits, 32 data inputs,
16 changing mask bits and three enables. The low mask bits are always
high, `A_DLY` is high and BIST is disabled. Read and write enables
select the active operation. The data and mask checks apply on enabled
writes. The replay checks a worst path for each dynamic input and read
bit in each direction of analysis. It does not enumerate every
combination of conditional arcs or prove functional reachability.

## Reproduce the checks

From the repository root, run the source checks with Python 3.11 or newer.
These require no PDK. The [checker](../tools/constraint_contract.py)
recognizes the current template and ordered SDC commands. Changes to the
template or Tcl require a fresh review.

```sh
python3 -m unittest discover -s tests -p 'test_constraint*.py'
python3 tools/check_timing.py --output reports/local/day27/constraints.json
cmp reports/day27_constraints.json reports/local/day27/constraints.json
```

The extracted replay also needs the exact archived run, OpenSTA and PDK
from the [Day 18 manifest](../reports/day18_gds_repair.json). Use the
listed LibreLane image and set `PDK_ROOT` to the directory containing
`ihp-sg13cmos5l`. The raw route, SPEF and libraries are local build
artifacts and are absent from a clean checkout.

```sh
run=reports/local/day18-physical/src/runs/closed
python3 tools/check_timing.py --replay "$run" "$PDK_ROOT/ihp-sg13cmos5l" \
    --output reports/local/day27/sta.json
cmp reports/day27_routed_timing.json reports/local/day27/sta.json
```

The [runner](../tools/check_timing.py) checks the design source hashes,
saved netlist, exported SDC, nominal SPEF and nine library hashes.
It reads the source SDC with `CLOCK_PERIOD=50` and ideal clocks disabled.
The [Tcl queries](../tools/constraint_paths.tcl) check the clock properties,
timing diagnostics and per-pin coverage. The runner rejects unexpected
missing parasitics, missing or duplicate lanes, warnings, failed checks
and a difference greater than 0.00001 ns from the saved chip slack.

For a new layout, repeat the [physical flow](monitor-integration.md#reproduce-locally)
and review its own extraction, hashes and warnings before updating any
reference. The [digital regression](regression.md) checks the source
budget separately. The replay does not establish a maximum frequency,
other RC corners, asynchronous reliability, external SPI timing or
silicon behavior. See the [reset and input review](reset-and-cdc.md)
for the eight-tick SPI contract and required board work.
