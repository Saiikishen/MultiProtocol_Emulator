# Tiny Tapeout wrapper verification

For all ten RTL pin tests, protocol examples, model comparisons and bounded proofs,
follow the [digital regression guide](../docs/regression.md). The commands below
also let you run individual examples and compare RTL with routed gates.

The four tests in [test.py](test.py) run at both RTL and gate level. They
use the project assembler and packet codec. All interaction with the design
goes through the public pins, including program loading and readback.
The [Linux driver test](host_driver.py) runs in RTL and exercises an interrupted
fetch and a warm reload. See the [host guide](../docs/host-driver.md) to run
it separately or try the example with a Linux host.
The separate [SPI timing test](host_timing.py) measures 48 back-to-back
calls across four workloads. See [host timing](../docs/host-timing.md)
for the rerun command and the limits of the simulated GPIO timings.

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

Run the duplex exchange once disarmed and again armed. The monitor watches
RX on GPIO 1. The low start bit of `93` lasts 174 ticks because its first
data bit is high. Set a 173-tick limit so this valid byte deliberately
triggers WIDTH. Check the captured edge, both PCs, both phases and flags.
RX changes 7 ns after a falling clock edge. The test samples RX on the
following rising edge and compares all 9,744 TX, enable and input samples.
Both duplex runs must also start driving after the same number of ticks.

The GPIO SPI controller test loads four programs, one per SPI mode, over the
dedicated mode-0 host port. Core 0 drives SCK, MOSI and active-low CS on GPIO
0, 1 and 3. The independent target supplies MISO on GPIO 2. It samples
`96 03 81` and returns `42 D9 17` MSB first. In each mode the test requires
48 edges with no inter-byte pause, 50 clocks per half-period, 63 clocks of
CS setup and 57 clocks of CS hold. It checks both 50-clock idle guards,
output release, the three received words, the completion count and the
absence of a core failure. The GPIO exchange occurs while the host fetches
the START reply.

In every mode, the target returns the simulated levels of CS, SCK and
MOSI to the input pins along with MISO. Without that feedback the
monitor could see an idle select line throughout the exchange. Check the
active-low CS pulse against an upper limit one tick shorter than the
expected width. At the default settings the pulse spans 2,470 ticks.
Compare all 2,570 samples per mode, including both idle guards, and the
delay to the first enabled output. Restore the outgoing bytes before
each START because the firmware overwrites them with received data.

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

Day 19 repeats the armed and disarmed reads with 29, 30 and 31 extra
ticks on the fifth clock. Low intervals of 129 and 130 must leave the
slot empty. At 131 only WIDTH must fire. All successful transfers must
return the same two bytes. The firmware WAIT timeout stays at 256 ticks.

The final pair withholds the fifth rise. Check the monitor's MISSING
record and the core's WAIT_TIMEOUT independently. Both timestamps must
equal the fifth falling edge plus 358 ticks. The controller must release
both lines at +470 while the target keeps SCL low. A monitor ACK must
leave the core record intact. The host releases the simulated target
and acknowledges the disarmed run's timeout before repeating the fault.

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

## Compare monitor observations across RTL and gates

Use the default firmware settings and separate fresh build directories.
Capture the complete Make output including the Icarus compile command.
For example, from a clean checkout in Bash with the gate netlist and
PDK set up as described above, run the following.

```sh
set -eo pipefail
mkdir -p reports/local/day19
make -C test PWD=. 2>&1 | tee reports/local/day19/rtl.log
python3 -m cocotb_tools.check_results test/results.xml
make -C test PWD=. GATES=yes 2>&1 | tee reports/local/day19/gates.log
python3 -m cocotb_tools.check_results test/results.xml
python3 tools/compare_monitor_pins.py --rtl reports/local/day19/rtl.log \
    --gates reports/local/day19/gates.log
```

The [comparator](../tools/compare_monitor_pins.py) accepts either a single
log or a list of fresh filtered runs for each view. The four pin tests
must each pass once per view. Each `ISOLATION` line represents a direct
byte comparison of armed and disarmed traces inside the testbench.
Across views, the script compares sample counts, SHA-256 hashes of the
traces and every byte of the 24-byte monitor replies. Check the XML and
the netlist checksum separately. See the [Day 19 results](../reports/day19_monitor_isolation.json)
for the exact local build. Keep edited firmware experiments separate.

## Compare WAIT and polling

From the repository root in Bash, use the Python environment described
above. The first command exports the three standalone assembly files,
checks the instruction samples against an independent schedule and
reproduces the [reference measurements](../reports/day20_wait_benchmark.json).

```sh
set -eo pipefail
out=reports/local/day20
python3 tools/run_wait_benchmark.py --program-dir "$out/programs" --output "$out/model.json"
cmp reports/day20_wait_benchmark.json "$out/model.json"
make -C test PWD=. COCOTB_TEST_MODULES=benchmark_wait \
  COCOTB_RESULTS_FILE="../$out/rtl.xml" 2>&1 | tee "$out/rtl.log"
python3 -m cocotb_tools.check_results "$out/rtl.xml"
python3 tools/run_wait_benchmark.py --rtl-log "$out/rtl.log" --output "$out/rtl-checked.json"
```

The [pin test](benchmark_wait.py) uploads one batch per method and
runs it twice, alone and alongside the GPIO 2 pulse program. Look for
six `BENCH` lines, 259 trials each. The bench checks every output and
enable bit, including idle gaps and the peer waveform. The log checker
compares SHA-256 hashes of the scheduled synchronized stimulus followed
by the observed enable and output bytes. Retain the Make compile line
and the cocotb summary. A partial run, a stale log from the wrong build
or a mismatch fails the check. See the [timing table](../daily_updates/Day20.md)
for definitions and limits.

For a local LibreLane route, supply its run directory and matching
CMOS5L PDK root. Use Icarus 13 or add `--icarus-prefix` with the path
to its extracted `usr` directory. The [runner](../tools/run_routed_gates.py)
checks the route metrics and both SRAM instances, then prints the path
to a fresh simulation log. Use that path for `GATE_LOG` below.

```sh
python3 tools/run_routed_gates.py "$RUN_DIRECTORY" --pdk-root "$PDK_ROOT" \
  --wait-benchmark --output "$out/gates.json"
python3 tools/run_wait_benchmark.py --rtl-log "$out/rtl.log" --gate-log "$GATE_LOG" \
  --output "$out/both-checked.json"
cmp reports/day20_wait_benchmark.json "$out/both-checked.json"
```

The [RTL workflow](../.github/workflows/test.yaml) runs the RTL comparison
separately before the standard four wrapper tests. The Tiny Tapeout
gate workflow still runs those four tests. The optional benchmark on
the local post-fill netlist has its [own report](../reports/day20_routed_gates.json).

## Stress the mailboxes during host traffic

Use the environment above and run these commands in Bash at the
repository root. The [pin test](concurrent_stress.py) uploads two
38-word programs, [core 0](../firmware/examples/stream_tx.asm) and
[core 1](../firmware/examples/stream_rx.asm), through SPI. Both send
two successive 16-bit words before reading the peer FIFO. Each compares
every received word with the expected sequence. An out-of-order word
halts the receiver and breaks the expected GPIO schedule.

```sh
set -eo pipefail
out=reports/local/day21
mkdir -p "$out"
make -C test PWD=. COCOTB_TEST_MODULES=concurrent_stress \
  COCOTB_RESULTS_FILE="../$out/rtl.xml" 2>&1 | tee "$out/rtl.log"
python3 -m cocotb_tools.check_results "$out/rtl.xml"
python3 tools/check_stream.py --rtl-log "$out/rtl.log" --output "$out/stream.json"
cmp reports/day21_stream.json "$out/stream.json"
```

The test requires a request every 40 ticks on GPIO 0 and a response
eight ticks later on GPIO 1. It feeds the driven pins back into the
input port, with unused inputs low. After 1,024 pairs it withholds
the response and checks the first MISSING record, queues, ownership
and individual STOP and START effects. The [cycle replay](../tools/check_stream.py)
uses the observed control ticks to check the complete pin trace,
both mailbox contents on every stream tick and final RAM readback.
The [saved report](../reports/day21_stream.json) includes the trace
hash. The [workflow](../.github/workflows/test.yaml) repeats this RTL
test separately from the standard wrapper suite.

To repeat the [local gate run](../reports/day21_routed_gates.json),
use the same setup as the WAIT comparison. Set `GATE_LOG` to the
fresh simulation log path printed by the first command. Keep the
complete build logs so the checker can distinguish RTL and gates.

```sh
python3 tools/run_routed_gates.py "$RUN_DIRECTORY" --pdk-root "$PDK_ROOT" \
  --concurrent-stress --output "$out/gates.json"
python3 tools/check_stream.py --rtl-log "$out/rtl.log" --gate-log "$GATE_LOG" \
  --output "$out/both-checked.json"
cmp reports/day21_stream.json "$out/both-checked.json"
```

Run the separate [timestamp rollover scenarios](host/README.md#deadlines-across-timestamp-wrap)
with `python3 tools/run_host_rtl.py --output-dir reports/local/day21/host`.
Only that integrated RTL bench seeds the timestamp. The wrapper tests
use the reset value and external pins throughout.

## Retry a snapshot during fault recovery

The [recovery test](fault_recovery.py) loads [core 0](../firmware/examples/fault_recovery.asm)
and [core 1](../firmware/examples/fault_peer.asm) through the serial port.
It starts both cores with empty FIFOs and GPIO 6 and 7 low. Run these
commands from the repository root in the same environment as the
regular wrapper tests.

```sh
set -eo pipefail
out=reports/local/day22
mkdir -p "$out"
make -C test PWD=. COCOTB_TEST_MODULES=fault_recovery \
  COCOTB_RESULTS_FILE="../$out/rtl.xml" 2>&1 | tee "$out/rtl.log"
python3 -m cocotb_tools.check_results "$out/rtl.xml"
python3 tools/check_recovery.py --rtl-log "$out/rtl.log"
cmp reports/day22_recovery.json "$out/recovery.json"
```

The host cuts a 40-byte fetch short at **22 bytes**, after the CRC.
While READY stays high, GPIO 7 releases the firmware. Core 0 executes
ACK and later encounters a full outgoing mailbox when core 1 removes
the first word. The missing-response rule fires on that same edge.
The host waits 65,536 more ticks, retries the fetch from byte zero,
then submits a new read. The retry must contain the original failure.
The new command must return the replacement with saved queue depths
(2, 0). The peer must store `0x1234` and `0x1235` in order.

The [checker](../tools/check_recovery.py) replays the observed start
time and input schedule in the cycle model. It checks the 22-byte
prefix including CRC, all 40 replay bytes, both snapshots, the monitor
record and the GPIO output and enable trace. The
[Day 22 walkthrough](../daily_updates/Day22.md) gives exact expectations.
The [unit tests](../tests/test_fault_recovery.py) also exercise a missing
trigger, rollover, altered response bytes and incomplete logs.

For the [routed test](../reports/day22_routed_gates.json), use the same
route and PDK settings as the WAIT benchmark. Set `GATE_LOG` to the
simulation log path printed by the first command.

```sh
python3 tools/run_routed_gates.py "$RUN_DIRECTORY" --pdk-root "$PDK_ROOT" \
  --fault-recovery --output "$out/gates.json"
python3 tools/check_recovery.py --rtl-log "$out/rtl.log" --gate-log "$GATE_LOG" \
  --output "$out/both-checked.json"
cmp reports/day22_recovery.json "$out/both-checked.json"
```

The separate [serial ACK tests](host/README.md#fault-capture-during-serial-acknowledgment)
use internal RTL probes to check the one-tick boundaries on each core.
Run `python3 tools/run_host_rtl.py --output-dir reports/local/day22/host`.
The wrapper test above uses only external pins.

## Try a different protocol without changing RTL

The [request and acknowledgment example](../firmware/examples/request_ack.asm)
is four instructions. Core 0 raises REQ on GPIO 0, waits for ACK on GPIO 1
for up to 16 ticks, lowers REQ and halts. A timeout also saves a record.
The [simulated peer](try_handshake.py) replies on the first run and stays
silent on the second. The test only observes external pins and SPI replies.

Use Linux with Python 3.11 or later, Make and Icarus Verilog. From the
repository root in a virtual environment, run these commands. The first
build fetches the pinned SRAM models. Use `OFFLINE=yes` with a populated
cache.

```sh
python3 -m pip install -r test/requirements.txt
make -C test PWD=. COCOTB_TEST_MODULES=try_handshake
python3 -m cocotb_tools.check_results test/results.xml
```

The [pin host](test.py) assembles the file, assigns output ownership,
sends the image and its CRC through the simulated mode-0 SPI port and
starts the same image twice. Look for these lines in the log.

```text
ACK=True, REQ high for 11 ticks, cause=0
ACK=False, REQ high for 20 ticks, cause=1
```

With no ACK, WAIT executes two ticks after REQ rises. Sixteen more ticks
reach the deadline and the next PIN takes two ticks. SPI reads back
`WAIT_TIMEOUT` at PC 1. HALT releases the pin in both runs.

To change the deadline, edit `WAIT 1, HIGH, 16` to `WAIT 1, HIGH, 24`.
Rerun the Make command. The original expectation should fail with
`Expected 20 ticks, measured 28`. In `try_handshake.py`, change
`(False, 20)` to `(False, 28)` and run again. Both runs should pass.
The early reply still takes 11 ticks. For a different exchange, edit the
firmware and specify the peer behavior and expected pin timing separately.

This optional example is separate from the four default pin tests.
For the [SPI controller](../docs/spi-controller.md), change
`half, setup, hold = 50, 63, 57` to `100, 63, 57` in
`test_spi_controller_pins` in [test.py](test.py). At 20 MHz, this changes
SCK from 200 kHz to 100 kHz. The following command assembles the
[template](../firmware/spi/controller.asm.in) and uploads each mode in turn.

```sh
make -C test PWD=. COCOTB_TEST_FILTER=test_spi_controller_pins
python3 -m cocotb_tools.check_results test/results.xml
```

Run edits in a scratch copy so the original regression stays reproducible.
Both examples use the simulated SPI pins. They require no physical board.
