# Day 7 • Dual-core Tiny Tapeout integration

13 December 2026

The [fabrication top](src/project.v) now instantiates the complete
[serial emulator](src/mpe_system.v). Both cores, two private SRAMs, the SPI
loader and the shared timestamp are present in the design sent for hardening.
The Day 1 adder results remain historical.

## What the external pins prove

The [wrapper test](test/test.py) uses only chip pins. It holds CS high during
reset, reads INFO and allocates GPIO 0 to core 0 and open-drain GPIO 7 to core 1.
Each program goes through BEGIN, WRITE_PROGRAM and COMMIT with a checked CRC.

| Step | Expected observation |
| --- | --- |
| START_BOTH | The first nonzero output-enable mask is `0x81`. GPIO 0 drives high and GPIO 7 drives low on the same clock edge. |
| Sample and store | Core 1 reads the synchronized input vector and stores it in data word zero. |
| STOP core 1 | GPIO 7 releases. GPIO 0 stays high with output-enable mask `0x01`. |
| READ_DATA | The host receives `5a 00` from the stopped core's SRAM. |
| Disable and re-enable | Outputs release and a fresh START returns NO_PROGRAM. Reload programs and initialize required data. |

The testbench drives the input vector separately from the output and enable
signals. A board needs pull-ups on open-drain lines and safe external drive
ownership. The [pin map](docs/pin-map.md) assigns dedicated inputs 0–2 to
CS, SCK and MOSI and dedicated outputs 0–1 to MISO and READY. MISO drives zero
while idle. See the [serial contract](docs/spi-link.md) before sharing a bus.

## Local and GitHub verification

[Source c9dbd00](https://github.com/Saiikishen/MultiProtocol_Emulator/commit/c9dbd004c1cbc95b67f2be03c31f898cf1d63ce3)
passed the following checks. The [CI record](reports/day7_ci.json) links
each workflow and includes file hashes. The memory, core and host simulations
and structural results agree between the local and downloaded reports.

| Check | Passed |
| --- | --- |
| [Wrapper RTL](https://github.com/Saiikishen/MultiProtocol_Emulator/actions/runs/49086605049) | One complete dual-program sequence, 4,562,125 ns simulated |
| [Serial system](https://github.com/Saiikishen/MultiProtocol_Emulator/actions/runs/49086605068) | 19 scenarios with 18,147 checks plus six controller fault scenarios with 789 checks |
| [Core regression](https://github.com/Saiikishen/MultiProtocol_Emulator/actions/runs/49086605020) | All 29 operations, 369 cases, 200,827 edges, 602,481 comparisons |
| [SRAM adapters](https://github.com/Saiikishen/MultiProtocol_Emulator/actions/runs/49086605063) | Ten scenarios, 16,209 checks including 500 randomized cycles |
| [Model and tools](https://github.com/Saiikishen/MultiProtocol_Emulator/actions/runs/49086605095) | 76 Python tests |
| [Tiny Tapeout documentation](https://github.com/Saiikishen/MultiProtocol_Emulator/actions/runs/49086605070) | Project documentation generated |
| Local structural checks | Verilator lint and Yosys structural checks passed with two retained SRAM instances |

### Local gate simulation before routing

The same pin test passed on the local Yosys/ABC netlist with two functional
SRAMs. Icarus 12 initially produced unknown values on reset release with
the standard-cell models. Repeating the check with the flow's Icarus 13.0
and cocotb 2.0.1 passed without editing those models. The [simulation
record](reports/day7_mapped_test.json) identifies the netlist and inputs.
This checks mapped logic before physical synthesis and clock-tree insertion.
The routed design has a separate gate-level test.

## Physical design decisions

The [project manifest](info.yaml) supplies the same nine Verilog files to the
RTL test and the 8×4 CMOS5L flow. For simulation the vendor functional models
replace the SRAM black box. The [physical configuration](src/config.json)
uses GDS, LEF, CDL and three Liberty views for each 512×32 macro. Stable
instance names allow the flow to match each bank to its power connections.

| Bank | Requested origin in µm | Orientation | Placement intent |
| --- | --- | --- | --- |
| `system_i.engines.memory.bank0.sram` | 677.76, 3.78 | FS | Bottom, signal pins toward the center |
| `system_i.engines.memory.bank1.sram` | 677.76, 514.08 | N | Top, signal pins toward the center |

Both banks line up with the same Metal4 columns. Each bank connects VDD! and
VDDARRAY! to VPWR and VSS! to VGND. The [Tiny Tapeout SRAM example](https://github.com/TinyTapeout/ttihp-cmos5l-sram-example/tree/15ac9bc8560384d1ca7b24e5df0b7b82357d98db)
provides the grid and post-PDN stripe extension. [Attribution](ATTRIBUTION.md)
records its origin. The [competition FAQ](https://blog.janestreet.com/protocol-emulator-asic-competition/#faq)
explains why SRAM power needs special attention.

The initial PDN check runs before stripe extension. As in the example, this
configuration permits intermediate PDN errors and uses the separate KLayout
precheck on the final GDS because the SRAM abstract obstructs supply columns
in Magic. Magic DRC and the fatal abstract-overlap check are disabled.
Inspect the final rail connections, IR connectivity, LVS and KLayout results
before accepting the layout.

### Timing assumptions

I chose **20 MHz** as an initial feasibility target. The same [constraints](src/mpe.sdc)
apply during place and route and final timing analysis. The 50 ns clock budget
includes 0.25 ns uncertainty, a 0.15 ns clock transition, 0–10 ns input and
output delays, a 6 fF output load and 0.95/1.05 early and late derates.
The engines, loader and SRAMs share `clk`. SCK is a sampled input.

The fast SRAM model is characterized at 1.32 V and −55 °C. It is paired
with the −40 °C standard-cell model as a proxy. Typical and slow pairs use
1.20 V at 25 °C and 1.08 V at 125 °C. The mixed fast corner needs review.
Static timing alone cannot establish external SPI margins or metastability
behavior. The test's eight-clock minimum half-period is 400 ns at this target.

### Area estimate before routing

The [Yosys/ABC area report](reports/day7_area_screen.json) maps the wrapper
to 17,355 nominal CMOS5L standard cells. It verifies the two SRAM instance
names against the floorplan and checks the library and exclusions by SHA-256.

| Item | Area in µm² |
| --- | ---: |
| Mapped standard cells | 261,338.58 |
| Two SRAM outlines | 159,439.80 |
| Combined | 420,778.37 |
| Full 8×4 boundary | 1,225,257.06 |

The combined estimate occupies **34.34%** of the die. It excludes clock-tree
buffers, ties, filler cells, placement margins, power and routing. LibreLane
can choose a different mapping. Use the physical results for the routed design.

## Physical run

[First 8×4 emulator workflow](https://github.com/Saiikishen/MultiProtocol_Emulator/actions/runs/49086605151)
uses the [pinned Tiny Tapeout action](.github/workflows/gds.yaml) and LibreLane
3.1.0rc1. The initial functional checkpoint was taken while hardening was
still in progress. Routing, power connectivity, timing, LVS, precheck and
post-route gate simulation require separate results for this top.

## Reproduce the checks

Use Linux or WSL, Python 3.11+, GNU Make, Icarus Verilog, Verilator and Yosys
with ABC. From the repository root, prepare the test environment once.

```sh
python3 -m venv "$HOME/.venvs/multiprotocol-emulator"
source "$HOME/.venvs/multiprotocol-emulator/bin/activate"
python -m pip install -r test/requirements.txt
```

```sh
bash tools/run_baseline.sh
python3 -m unittest discover -s tests
python3 tools/run_memory_rtl.py
python3 tools/run_core_rtl.py
python3 tools/run_host_rtl.py
python3 tools/map_emulator.py
```

The first run fetches pinned PDK model and library files. With the caches in
place, use `OFFLINE=yes bash tools/run_baseline.sh` and add `--offline` to
the RTL and area runners. The area command regenerates the tracked estimate.
The wrapper runner stores logs under `reports/local`.

To repeat the local gate test, use a fresh checkout with Icarus 13 on PATH
and `PDK_ROOT` pointing to a directory containing `ihp-sg13cmos5l` at the
[recorded IHP revision](https://github.com/IHP-GmbH/IHP-Open-PDK/tree/e73adb4045731ddec21634146d536380057f6a26).
After the mapping step, run the following commands.

```sh
cp -n reports/local/day7-audit/gate_level_netlist.v test/gate_level_netlist.v
make -C test GATES=yes
python3 -m cocotb_tools.check_results test/results.xml
```

Keep the mapped netlist separate from the routed submission. Use GitHub Actions →
`gds` → Run workflow on the selected revision for the full physical flow.

## Next checks

Review the [project checklist](docs/project-status.md) before adding hardware.
The one-core comparison, diagnostics overhead, hardware host driver, complete
protocol firmware and independent monitor remain open. AI assisted the
integration and tests. Separate simulations, the reference model, pinned
vendor views and physical checks provide independent ways to detect errors.
