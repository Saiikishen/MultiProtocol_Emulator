# Tiny Tapeout wrapper verification

The same cocotb test drives the eight Tiny Tapeout ports in RTL and gate-level
simulation. It uses the project assembler and packet codec. All interaction with
the design goes through the public pins, including program loading and readback.

The test resets the chip and checks INFO against the literal memory geometry.
It loads different images into the two private SRAM banks and starts them with
one START_BOTH request. The first instruction on each core must enable GPIO 0
and GPIO 7 on the same system edge. GPIO 0 drives high and the open-drain GPIO 7
drives low. Core 1 samples the input lanes and stores the value in data word 0.
After stopping only that core, the host reads back the expected word over SPI
while core 0 continues driving. Disabling the wrapper must release the pins and
invalidate the images. An attempted start after re-enable must return NO_PROGRAM.

Each SPI window checks reserved outputs, the MISO preamble, response CRC,
sequence, zero padding and READY consumption. The simulated clock period is
50 ns and each serial half-cycle lasts eight clock periods. The simulation
uses functional cell models and establishes no physical timing margin.

From the repository root, use a Linux Python environment with Icarus and Make.

```sh
python3 -m pip install -r test/requirements.txt
make -C test
python3 -m cocotb_tools.check_results test/results.xml
```

The RTL build reads the source sequence directly from `info.yaml`. Both builds
verify and cache the two pinned IHP SRAM simulation files under
`reports/local/pdk-sram/`. Pass `OFFLINE=yes` to Make for a cached run.
The first download requires network access. A missing or modified model fails
the build. The separate [serial integration suite](host/README.md) checks
adversarial packets, response replay and host timing isolation in more detail.

For gate-level tests the pinned Tiny Tapeout action installs the CMOS5L PDK
identified in the submission and copies the unpowered submission Verilog to
`test/gate_level_netlist.v`. To reproduce with that netlist and matching
`PDK_ROOT` already available, run the commands below.

```sh
make -C test GATES=yes
python3 -m cocotb_tools.check_results test/results.xml
```

The GL build uses the submitted netlist, CMOS5L cell models and the two
functional SRAM views. It excludes project RTL. Power connectivity needs
separate checks on the powered netlist and layout. Inspect the pin-only waveform
from the test directory with `gtkwave tb.fst tb.gtkw`.
