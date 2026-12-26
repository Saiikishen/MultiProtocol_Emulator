# Tiny Tapeout wrapper verification

The same cocotb tests drive the eight Tiny Tapeout ports in RTL and gate-level
simulation. They use the project assembler and packet codec. All interaction with
the design goes through the public pins, including program loading and readback.

The mailbox test resets the chip and checks INFO against the literal memory geometry.
It loads different images into the two private SRAM banks and starts them with
one START_BOTH request. The first instruction on each core must enable GPIO 0
and GPIO 7 on the same system edge. GPIO 0 drives high and the open-drain GPIO 7
drives low. Core 1 samples the input lanes and stores the value in data word 0.
The [client](../firmware/examples/mailbox_client.asm) sends the sample to
the [worker](../firmware/examples/mailbox_worker.asm). The worker XORs the
sample with 0xBEEF, replies and queues a completion token. A live clear must
fail with CORE_RUNNING. Both snapshots must be empty. After stopping core 1,
the host reads 0x005A and 0xBEB5 from its data words while core 0 keeps driving.
Counts must still be [1, 0]. The [failure example](../firmware/examples/mailbox_failure.asm)
then fills the other queue, times out on SEND at PC 2 and consumes the token.
The test checks the saved pair [1, 2] against live [0, 2], compares the legacy
12-byte prefix and verifies that core 0 has no record. Disabling the wrapper
must release the pins, empty both queues, clear the record and invalidate
the images. Restart must return NO_PROGRAM.

The full-duplex UART test uploads the 8E1 programs in chunks of up to eight
instructions. Core 0 drives GPIO 0 for one idle bit and five contiguous frames
at 174 system clocks per bit. The test checks all 9,744 driven ticks against
the expected waveform and checks release at the next tick. It repeats this
test while core 1 receives a different stream on GPIO 1 and the host reads
STATUS during reception. The external sender flips the second parity bit.
SPI readback must show the error on that byte, three clean subsequent bytes,
five complete records, no false starts and no core failure snapshots.

The GPIO SPI controller test loads four programs, one per SPI mode, over the
dedicated mode-0 host port. Core 0 drives SCK, MOSI and active-low CS on GPIO
0, 1 and 3. The independent target supplies MISO on GPIO 2. It samples
`96 03 81` and returns `42 D9 17` MSB first. In each mode the test requires
48 edges with no inter-byte pause, 50 clocks per half-period, 63 clocks of
CS setup and 57 clocks of CS hold. It checks both 50-clock idle guards,
output release, the three received words, the completion count and the
absence of a core failure. The GPIO exchange occurs while the host fetches
the START reply.

The I2C controller test configures GPIO 0 (SCL) and GPIO 1 (SDA) as
open-drain outputs. A [simulated target](../emulator/i2c_target.py) resolves
the two wires with pull-ups on every system tick. Core 0 writes register
pointer `23` to address `50` (hex), issues a repeated START, reads `A5 5A`
and ends with STOP. The target must see address bytes `A0` and `A1`, an ACK
after `A5` and a NACK after `5A`. Each data and ACK clock has 100 low and
100 high ticks at 20 MHz, except that the target stretches the fifth low
phase by 37 ticks. The test checks both STARTs, STOP, bus release and the
absence of any active high drive. Host SPI readback must show the two
received bytes, one acknowledged write, two completed reads, success
status and an empty core 0 failure snapshot.

Day 18 repeats that register read with the timing monitor first disarmed
and then armed. The host overwrites receive and status words before each
run to expose stale results. The test compares GPIO outputs, output
enables and resolved bus levels on every tick through 100 ticks after
STOP. The two traces matched across 11,320 samples in RTL, the
[pre-placement mapped design](../reports/day18_area.json) and the
[routed post-fill netlist](../reports/day18_routed_gates.json).

The [SPI monitor commands](../docs/host-interface.md#timing-monitor-commands)
set a 130-tick upper bound on SCL low. The disarmed read must leave the
slot empty. The armed read must save WIDTH, interval 137, GPIO `0xfd` and
core 0 waiting at PC 77. The target resolves the fifth SCL rise between
clock edges. Two input stages sample it and the monitor captures it on
the third rising edge. The local runs observed the rise at tick 326,497
and read the saved timestamp 326,500. The test derives this expectation
from reset release and observed pin timing on every run. An acknowledgment
must clear the record while keeping the monitor configured and armed.

Each host SPI window checks reserved outputs, the MISO preamble, response CRC,
sequence, zero padding and READY consumption. The simulated clock period is
50 ns and each host serial half-cycle lasts eight clock periods. The simulation
uses functional cell models and establishes no physical timing margin.

From the repository root, use a Linux Python environment with Icarus,
Verilator and Make. The lint target checks the fabrication sources with the
SRAM declaration in place of the simulation model. It needs no PDK download.

```sh
python3 -m pip install -r test/requirements.txt
make -C test lint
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
