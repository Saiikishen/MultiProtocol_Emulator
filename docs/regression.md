# Reproduce the digital regression

Use a fresh checkout of the revision you want to verify. The
[runner](../tools/run_regression.py) covers the Python model and demos,
functional SRAM models, RTL, wrapper pins, lint and bounded proofs.
See the [Day 28 results](../reports/day28_regression.json) and
[firmware and seed manifest](../reports/day23_manifest.json).

## One command after setup

Use Linux or WSL with Python 3.11 or newer, GNU Make, Icarus Verilog,
Verilator and Yosys. Day 23 used Icarus 12.0, cocotb 2.0.1 and Yosys 0.33.
From the repository root, activate a virtual environment and install the
[pinned Python packages](../test/requirements.txt).

```sh
python3 -m venv .venv
. .venv/bin/activate
python3 -m pip install -r test/requirements.txt
python3 tools/run_regression.py
```

The first run fetches two IHP functional SRAM models into
`reports/local/pdk-sram/` and verifies their pinned Git blob IDs.
For an offline run, copy just those two Verilog files from a verified
cache into the same directory and run the following command.

```sh
python3 tools/run_regression.py --offline
```

Each invocation prints its own `reports/local/regression-*/` directory.
Keep its logs, XML files, exported programs and `summary.json` together.
An unexpected result gives a nonzero exit. The runner writes the summary
only after all checks pass. Use the exit status and the new directory
together. An older summary says nothing about a new run.

## How to read a run

1. The manifest records Python random seeds in source order, the SRAM
   xorshift initializer and cocotb seed `230023`. It also records source
   digests and SHA-256 hashes of little-endian program bytes for 11 static
   images and seven generated examples.
2. Three temporary copies each run the [request and acknowledgment test](../test/try_handshake.py).
   Each must exit unsuccessfully for one specific reason. The table below
   gives the expected evidence. These copies never edit the checkout.
3. The healthy run uses the original firmware. It checks the Python suite,
   memory sizing, host and monitor examples, duplex UART, all four SPI
   modes and I2C. It compares each exported program against the manifest.
4. Verilator checks the fabrication source list. Icarus and Yosys run the
   memory, core, serial host and monitor checks. See [formal assumptions](formal-checks.md)
   for the five assertion queries and the separate reachability trace each
   must produce. Two further temporary RTL copies deliberately break
   ownership and wait timing. The solver must find both errors.
5. Seven cocotb invocations must contain all ten expected tests, with the
   recorded seed and no skips. The runner compares the [monitor traces](../reports/day19_monitor_isolation.json)
   with the saved records and digests. It compares the [WAIT](../reports/day20_wait_benchmark.json),
   [stream](../reports/day21_stream.json) and [recovery](../reports/day22_recovery.json)
   reports byte for byte. The [SPI host test](../test/host_driver.py)
   uses the [editable configuration](../firmware/host/bit_count.json)
   and records the interrupted fetch, earlier faults, ownership change
   and result in `pins.host_driver`. Only the physical GPIO adapter is
   replaced by simulation pins. Hardware remains untested.
6. The [memory checks](memory-plan.md#day-24-transfer-limits) compare
   `capacity.json` and `capacity/capacity_rtl.json` byte for byte with
   the [model](../reports/day24_capacity.json) and
   [RTL](../reports/day24_capacity_rtl.json) reports. They cover maximum
   transfers, invalid lengths and private bank readback. The assembly
   sweep measures 79 profiles. Only the listed settings run full transfers.
7. The [wait simulations](formal-checks.md#full-length-simulation) exercise
   zero and 65,535 ticks. The runner checks all 32 case outcomes and compares
   `wait_bounds.json` with the [reference](../reports/day26_wait_bounds.json).
8. The [source timing check](timing-constraints.md) compares
   `constraints.json` with the [reviewed budget](../reports/day27_constraints.json).
   It checks the clock, ports, SDC and SRAM library mapping. Run the
   extracted timing replay separately with the archived route and PDK.
9. The Python suite reruns [31 protocol simulations](protocol-timing.md)
   against the [saved byte timing](../reports/day28_protocol_timing.json).
   The [mailbox sweep](mailbox-timing.md) compares the cycle model with
   both RTL cores and checks every FIFO occupancy. Its
   [55-case report](../reports/day28_mailbox_timing.json) must match
   byte for byte. The [host timing test](host-timing.md) checks 48 calls
   over the wrapper pins and compares the [four workloads](../reports/day28_host_timing.json).
   Each pin trace has its own checker log. For example, `host_timing.log`
   contains the simulation trace and `verify_host_timing.log` records
   the comparison. Keep both when investigating a mismatch.

| Isolated fault | Required observation | Evidence in the run directory |
| --- | --- | --- |
| WAIT deadline shortened from 16 ticks to 15 | Unanswered request falls after 19 ticks, expected 20 | `short_wait.xml` |
| READY held low | Host exhausts its 512-tick wait for CONFIG_PINS | `no_ready.xml` |
| MISO forced to X | Reading the digital output fails on an unknown value | `unknown_miso.xml` |
| GPIO 0 ignored in the peer conflict check | Counterexample to the ownership assertions | `formal/broken-ownership.log` |
| Wait expiration compares against two instead of one | Counterexample to the wait assertions | `formal/broken-wait.log` |

For each control the exit status alone is insufficient. A simulator
build failure, a missing testcase, a different error or an unexpected
pass stops the regression. The healthy handshake checks an 11-tick
acknowledged pulse and a 20-tick timeout. The checks on intentional
failures depend on the pinned cocotb error formats for pin tests and
the Yosys log format for the formal tests.

## Review changes to a candidate

The [editable example](../test/README.md#try-a-different-protocol-without-changing-rtl)
can run by itself during development. The full regression flags changes
to its recorded inputs. To inspect a planned firmware change before
updating the candidate, generate a separate file.

```sh
mkdir -p reports/local
python3 tools/regression_manifest.py --output reports/local/proposed.json
diff -u reports/day23_manifest.json reports/local/proposed.json
```

Review the instructions, buffer limits, program digests, input parameters
and test expectations. Preserve the old results with their revision.
A new candidate needs an updated manifest and a fresh run. Never use a
regenerated expected result to dismiss an unexplained difference.

The summary's `source_sha256` covers the source paths and byte digests
listed in `fingerprint()` in the runner. It excludes documentation,
Git metadata and generated local logs. Tool versions and the pinned
SRAM revision are recorded separately. The [wrapper workflow](../.github/workflows/test.yaml)
also checks the manifest, seed and exact test list. Use the runner for
the complete local sequence including the deliberate failures.

Physical verification is separate. See the [routed checks](monitor-integration.md#reproduce-locally)
and [gate simulation instructions](../test/README.md#compare-monitor-observations-across-rtl-and-gates).
A pass here does not establish physical timing, pad behavior, FPGA operation
or silicon performance.
