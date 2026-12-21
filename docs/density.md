# CMOS5L metal density on the Day 11 layout

**Keep the routed project GDS unchanged.** The four markers are global metal
minimums. The [project layer list](https://github.com/TinyTapeout/tt-support-tools/blob/a329b99ef7e38e8c7953c06e2a02fb94bf67dbdd/precheck/tech_data.py#L81-L97)
excludes Metal1–4 filler and reserves TopMetal1 drawing for the chip grid.
[Precheck enforces the list](https://github.com/TinyTapeout/tt-support-tools/blob/a329b99ef7e38e8c7953c06e2a02fb94bf67dbdd/precheck/precheck.py#L340-L360).
Tiny Tapeout [adds fill after assembly](https://github.com/TinyTapeout/tinytapeout-ihp-27a/blob/73ee85b216df5b258818d6c47f979b5ff3204c77/fill/Makefile#L19-L56).
Only a check of the actual assembled chip can close the issue.

## Measurements

All three columns use the same 1724.16 × 710.64 µm footprint and the same
[IHP density deck](https://github.com/IHP-GmbH/IHP-Open-PDK/blob/e73adb4045731ddec21634146d536380057f6a26/ihp-sg13cmos5l/libs.tech/klayout/tech/drc/rule_decks/density.drc#L710-L888).
The [measurements](../reports/day11_density_preview.json) use the exact GDS from
the [Day 11 local repair](../reports/day11_gds_repair.json).

| Layer | Whole-chip range | Routed macro | Reference preview | Experimental preview |
| --- | ---: | ---: | ---: | ---: |
| Metal1 | 35–60% | 41.44% | 41.86% | 41.86% |
| Metal2 | 35–60% | 15.67% | 24.70% | 35.45% |
| Metal3 | 35–60% | 22.36% | 26.81% | 35.72% |
| Metal4 | 35–60% | 19.72% | 30.38% | 43.47% |
| TopMetal1 | 25–70% | 0.00% | 45.59% | 45.59% |
| Density markers | | 4 | 3 | 0 |

The experimental preview also had zero markers in the IHP minimum-rule deck.
The original four findings remain in the macro report. Metal2 has just 0.45
percentage points of margin in the experiment.

## What changed in each preview

- **Reference** uses the PDK metal filler and TT27a Metal2 micro-fill pass.
  A temporary edge seal makes the block interior available to the PDK. A
  temporary no-fill region keeps the PDK from putting dummy shapes on TopMetal1.
  The tool removes both before measurement. It models 27 horizontal stripes
  from the [shuttle grid settings](https://github.com/TinyTapeout/tt-multiplexer/blob/7c96bba11fcc9f0926e276c397cb2293961ed35d/ol2/tt_top/build.py#L386-L470)
  and [power routing script](https://github.com/TinyTapeout/tt-multiplexer/blob/7c96bba11fcc9f0926e276c397cb2293961ed35d/ol2/tt_top/pdn.tcl#L12-L59).
  These shapes model coverage only. They have no via connections.
- **Experimental** replaces only the generated Metal2–4 fill. It fits smaller
  rectangles into unused space after placing larger ones. It respects no-fill
  regions, leaves 0.42 µm to routed metal and 0.60 µm between filler shapes,
  and checks dimensions, overlaps and the 5 nm grid. The tool extracts the
  emulator cell from the written candidate and compares its entire hierarchy
  against the original with KLayout.
- **Integration** requires Tiny Tapeout to check the real wrapper after adding
  adjacent projects, power routing and fill. An 800 µm density window extends
  beyond this 710.64 µm block. The local experiment cannot establish compliance
  for those windows. The custom pattern is a fallback to discuss with the
  integrator if the assembled chip needs more coverage. It has no verified
  post-fill extraction, timing, LVS or foundry signoff.

## Reproduce locally

Use KLayout 0.30.14 and Python 3 with the LibreLane image pinned in the Day 11
repair report. Set `PDK_ROOT` to the parent of `ihp-sg13cmos5l` from IHP
revision `e73adb4045731ddec21634146d536380057f6a26`. Set `GDS` to the
unfilled project GDS. From the repository root, use a new output directory.

```sh
mkdir -p reports/local
curl -fsSL https://raw.githubusercontent.com/TinyTapeout/tinytapeout-ihp-27a/73ee85b216df5b258818d6c47f979b5ff3204c77/fill/ihp_fill_m2_boost.lym \
  -o reports/local/ihp_fill_m2_boost.lym
python3 tools/run_density_preview.py "$GDS" reports/local/ihp_fill_m2_boost.lym \
  reports/local/density-day11
```

The runner verifies the boost file hash before invoking it and checks the
source GDS hash again at the end. Review `report.json` and the raw `.lyrdb`
files. A nonzero exit flags a failed computation, unexpected source or
reference findings, or any candidate markers. A zero exit applies only to
the preview. **Never submit the generated GDS files.** The release workflow
continues to use the original project layout.
