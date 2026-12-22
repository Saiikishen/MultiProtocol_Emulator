# Third-party attribution

This project incorporates source files, tests, configuration, workflows and
documentation from the **Tiny Tapeout IHP Verilog Project Template**, created
by the Tiny Tapeout authors and contributors.

- Upstream repository: https://github.com/TinyTapeout/ttihp-verilog-template
- Source branch: `cmos5l`
- Imported revision: [`231f26a58b8d2efbab25bef24b29c94362a431a3`](https://github.com/TinyTapeout/ttihp-verilog-template/tree/231f26a58b8d2efbab25bef24b29c94362a431a3)
- Original history and authors: https://github.com/TinyTapeout/ttihp-verilog-template/commits/cmos5l/
- License: **Apache License 2.0**, preserved in [LICENSE](LICENSE).

Original copyright and SPDX notices in the imported files are retained.
The replacement wrapper credits the template authors in place of the
unfilled 2024 author field in the upstream sample.
The imported template and its original example RTL are not represented as
original work by this project's author.

The current configuration was updated using the template's `main` revision
[`4b1204ab387b5ab94db1d57067051d8d89a2f83c`](https://github.com/TinyTapeout/ttihp-verilog-template/tree/4b1204ab387b5ab94db1d57067051d8d89a2f83c)
and the pinned Tiny Tapeout flow versions recorded in the baseline manifest.

This repository was initialized with fresh project history on 19 November 2026.
It does not include upstream commit ancestry. Original template provenance,
authorship and licensing remain acknowledged here and in the source files.
Older local project copies and reports are retained separately as historical
material; they are not validation evidence for this repository's current build.

Day 4 simulation downloads two unmodified SRAM Verilog models from the
[IHP Open PDK](https://github.com/IHP-GmbH/IHP-Open-PDK) at revision
`89d42ee6d2fd9b50b86a1aada6fee6673c3e6008`. They are copyright IHP PDK Authors,
licensed under Apache-2.0. Their original notices are retained in the downloaded
files. The fetch tool checks the exact upstream Git blob IDs and stores them
under ignored `reports/local/pdk-sram/`; these files are not original project RTL.
The new memory adapters instantiate the IHP macro by its exact name. See the
[memory study](docs/memory-plan.md) for upstream views and provenance.

Day 7 uses the [Tiny Tapeout CMOS5L SRAM example](https://github.com/TinyTapeout/ttihp-cmos5l-sram-example/tree/15ac9bc8560384d1ca7b24e5df0b7b82357d98db)
under Apache-2.0. The power-grid helpers `librelane_plugin_sram_pdn.py`,
`odb_stripes.py` and `src/pdn_cfg.tcl` come from that revision. Their source
notices credit Ken Pettit, LibreLane and Efabless. The SRAM black box and
physical configuration are adapted to two 512 x 32 instances, the 8x4
floorplan and this project's timing budget. The project wrapper and pin-level
test replace the template's adder example. The template's original license,
authorship and upstream history remain linked above.
