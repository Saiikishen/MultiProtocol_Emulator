# Day 27 timing warning review

**No unresolved static timing warning in the selected local build.**
At 50 ns the smallest setup slack was +25.531 ns and the smallest hold
slack was +81.3 ps. These numbers cover the routed dual-core design with
both SRAMs and the monitor, nominal RC and three
[corner combinations](timing-constraints.md). Fast logic at −40 °C uses
the −55 °C SRAM model. Other RC corners, pad and board margins, and
metastability remain outside this result.

## Which run counts?

The local run root is `reports/local/day18-physical/src/runs/closed`.
Step 46 resumed the `timing18` step 45 detailed route. The step 54
post-fill netlist, step 56 nominal SPEF and all three step 57
`checks.rpt` hashes match `netlist_sha256`, `spef_sha256` and
`route_checks.post_fill_checks_sha256` in the
[Day 18 report](../reports/day18_gds_repair.json). Use its
`post_fill.selected` results. The [initial maps](../reports/day18_timing.json),
input-only repair, `measured`, `trial*`, `refined*` and older replay
archives represent other stages or experiments. Separate Tiny Tapeout
runs need their own log review.

## Post-fill checks

Counts below are **per corner** under `57-openroad-stapostpnr/nom_*/`.
Each corner used the same routed layout.

| Observation | Evidence and disposition |
| --- | --- |
| No warnings, errors or violated paths in `sta.log` | Both `tns.*.rpt` values are zero. `checks.rpt` reports zero slew, capacitance and fanout violations. Steps 58 and 69–72 passed. |
| Two paths under `report_checks -unconstrained` | Both have required times and positive slack. They start at `ena` and end at the `_38490_` recovery check and `uio_oe[3]` respectively. The final `check_setup -verbose` section has no diagnostics for unconstrained endpoints, absent or multiple clocks, missing input delays, loops or generated clocks. |
| 30 unannotated drivers, zero partial | Step 50 lists five unused [wrapper inputs](../src/project.v), `ui_in[3]` through `ui_in[7]`. Step 36 of `timing18` inserted 25 dummy clock loads. In the step 54 netlist, `clkload0` through `clkload24` connect only their A inputs. The 19 buffer X and six inverter Y outputs have no sinks. This accounts for every entry. The filtered count is zero. |
| One `ORD-0039` in `filter_unannotated.log` | OpenROAD ignores the user startup file in Python mode. Step 57 `COMMANDS` passes the database and report explicitly. The filter completed and emitted both counts. |

### Why the clock heading conflicts with the paths

All three `clock.rpt` headers say `Virtual: yes` and `Propagated: no`.
In the pinned LibreLane 3.1.0rc1 image, lines 367–388 of
`librelane/scripts/openroad/sta/corner.tcl` set the display variable
`is_virtual` when the propagated property is true, leaving the displayed
`is_propagated` at its default. The separate propagation check uses the
actual property and leaves `unpropagated.rpt` empty.

Each `resolved.sdc` creates the clock on port `clk` and propagates it.
The first fast `min.rpt` path traces clock buffers to `_38343_/CLK` at
0.584329 ns and `_39944_/CLK` at 0.723934 ns. The
[OpenSTA check](../tools/constraint_paths.tcl) requires one real,
propagated clock sourced at that port. A failed property check blocks
acceptance even if a heading looks correct.

## Related routing and layout warnings

| Stage and warning | Evidence and remaining limit |
| --- | --- |
| `timing18` 01, 106 `TIMESCALEMOD` | All point to two generated `.bb.v` files in lint. The post-fill analysis reads delay data from Liberty and SPEF. |
| `timing18` 21, `PSM-0038`, `PSM-0039`, `PSM-0069` | Both rails failed before extending the SRAM stripes. The early reports contain 212 grid violations. Step 22 added 38 full-height stripes per rail. See step 59 for the final checks. |
| `timing18` 29, two `GRT-0281` | Before buffering, `clk` and reset had 1,894 and 1,891 terminals respectively. Step 55 of `closed` shows five loads on the clock input and three on `system_i.controller.rst_n`. All corners pass the final fanout check. |
| `timing18` 40 and 43, `GRT-0297`, `GRT-0273`, `GRT-0296` | Global routing relaxed the non-default rule for one congested trunk, `clknet_0_clk_regs`. Its final DEF retains the clock and rule tags. SPEF net `*19070` includes the driver and four loads. Evaluate the extracted route. A DEF tag alone cannot establish extra spacing. |
| `timing18` 46, unrecognized `routed.def` | The old repair skipped the layout-specific load edits. The [revised plan](monitor-integration.md#placement-clock-tree-and-routing) matched the new checkpoint. Step 58 in `closed` verified the repair. |
| 45–46, `DRT-0349`, and 53, 73 | Seven enclosure rules lacking `CUTCLASS` were skipped per router invocation. The final router violation count is zero. The wire-length threshold was unset and both Magic and KLayout DRC were skipped. Full GDS checks need separate evidence. |
| 59, `PSM-0043` ×34 and `PSM-0069` in `bridge-check/original.log` | The original VPWR check failed. [Geometry and connectivity checks](monitor-integration.md#layout-verification) matched all 34 crossings and 96 Magic fragments. Both rails passed with the analysis-only SRAM model. Missing `VSRC_LOC_FILES` limits IR results to default source locations. |
| 64, five inputs without antenna gate data | Step 63 LEF and step 50 disconnected pins identify the same five unused inputs. No critical pins are disconnected. The routed antenna check reports zero violating nets and pins. |

The seven configuration deprecations in `closed.log` concern five
`FP_PDN_*` settings and two `FP_IO_*` pin lengths. Their values match
the replacements in `closed/resolved.json`. Recheck them on a flow upgrade.

## Repeat the review

The raw logs are local. For the saved Day 18 route, run the
[constraint replay](timing-constraints.md) in the pinned environment.
For a fresh [physical build](monitor-integration.md#reproduce-locally),
use `run=src/runs/monitor` and inspect its own reports. The replay
requires the exact Day 18 inputs.

```sh
run=reports/local/day18-physical/src/runs/closed
python3 tools/check_timing.py --replay "$run" "$PDK_ROOT/ihp-sg13cmos5l"
```

For either run, read the warning summary and each corner's reports.
Inside the corresponding LibreLane image the first `sta` command
also identifies the exact clock reporting script.

```sh
cat "$run"/warning.log "$run"/*-openroad-stapostpnr/summary.rpt
sed -n '351,388p' "$(awk '$1 == "sta" {print $NF; exit}' "$run"/*-openroad-stapostpnr/COMMANDS)"
for d in "$run"/*-openroad-stapostpnr/nom_*; do
    grep -iE 'warning|error|violated' "$d"/sta.log "$d"/filter_unannotated.log
    cat "$d"/checks.rpt "$d"/clock.rpt "$d"/unpropagated.rpt
done
```

Reopen the review for a different layout, an unexpected diagnostic,
a missing active parasitic, a new unconnected pin or a failing check.
Reconcile driver names against that build's netlist before accepting
any filtered count.
