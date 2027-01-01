# Day 27 · Do the clock, I/O and SRAM constraints cover the routed chip?

1 January 2027

**The 20 MHz timing replay passed at all three corners.** The smallest
setup margin was 25.531 ns on the path from enable to GPIO 3 output
enable. The smallest hold margin was 81.3 ps between two registers.
The [Day 26 build on main](https://github.com/Saiikishen/MultiProtocol_Emulator/actions/runs/52955618676)
also passed GDS, precheck and gate simulation. That build and this local
replay are separate results.

[Timing assumptions and rerun commands](../docs/timing-constraints.md) · [Warnings](../docs/timing-warnings.md) · [Routed results](../reports/day27_routed_timing.json)

## What we checked

We reused the Day 18 post-fill design after verifying the source and
physical input hashes. OpenSTA read the current SDC, extracted parasitics
and nine library views. We left the RTL, firmware, 50 ns clock and
timing exceptions unchanged.

- Each corner returned 252 maximum and 252 minimum path results.
  The queries covered all 11 sampled inputs, enable and reset, raw CS
  to MISO and all 18 active outputs. Each SRAM contributed 60 dynamic
  input pins and 32 read data pins.
- An incorrect heading in LibreLane labeled the physical clock as virtual.
  We checked the tool's clock properties directly and traced the routed
  buffers. All 30 drivers without parasitics were either unused inputs
  or unconnected clock load outputs.
- The source check now runs in the [model workflow](../.github/workflows/model.yaml)
  and [digital regression](../docs/regression.md). The full replay requires
  the archived route. The fast SRAM model runs at −55 °C with −40 °C
  logic. Nominal RC, simulated inputs and a tile boundary load of 6 fF
  leave board timing, metastability and other RC corners open.

## Verification

The [local regression](../reports/day27_regression.json) passed 291
Python tests, nine pin tests and five formal checks. All 32 wait cases
passed. Ten monitor comparisons matched across 68,278 samples. Three
deliberate simulation failures and two altered RTL copies each triggered
the expected diagnostic.

AI assisted with the review and test code. We compared chip slack with
the earlier extraction and ran the timing queries twice. Both runs
returned the same margins and pin counts. Twelve tests exercise the
[source contract](../tests/test_constraint_contract.py) and
[path checks](../tests/test_constraint_paths.py). Deliberate changes
include an added false path, a missing SRAM bit, an ideal clock, a
wrong capacitance unit and an unexpected driver without parasitics.

## Six new checks before submission

The [checklist](../docs/project-status.md#performance-and-overload-verification)
now separates the original 36 items from six new ones. The timing
review closes one original item. All six new checks remain open.

| Question | Evidence still needed |
| --- | --- |
| Which work has a deadline? | Measure the largest service gap and jitter each protocol tolerates. Report bulk transfer rates separately. |
| Where can work block? | Trace cumulative delays across firmware, mailbox waits, SPI commands and host polls. Include simultaneous traffic. |
| Can either core starve? | Define retry, backoff and servicing rules. Test both FIFOs full. Prove bounded progress under explicit service assumptions. |
| What happens under overload? | Publish the rejection, loss, timeout and recovery policy for each resource. |
| How will we know? | Run sustained and burst traffic with independent word accounting. Check order, duplicates, peer timing and time to recover. |

## Next step

Start with the [Day 21 mailbox stream](../reports/day21_stream.json).
It delivered 2,048 words each way in 2.048 ms of simulation, or one
million 16-bit words per second per direction. Sweep offered load and
peer service delays to find where queuing or timeouts begin. That
single measured rate leaves the sustainable maximum open.

[Previous day](Day26.md) · [Daily index](README.md) · [Next day](Day28.md)
