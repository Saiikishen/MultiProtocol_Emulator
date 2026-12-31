# Day 25 · A Linux host for the programmable cores

31 December 2026

**The SPI host can load and verify firmware, diagnose a failed run and
start a replacement.** The driver runs against the Tiny Tapeout wrapper
in simulation. The Linux GPIO adapter uses the same SPI code and has
separate tests with a simulated GPIO library.

[Host guide](../docs/host-driver.md) · [Editable example](../firmware/host/bit_count.json) · [Pin test](../test/host_driver.py) · [Run results](../reports/day25_regression.json)

## Try the loader

```sh
python3 tools/mpe_host.py check firmware/host/bit_count.json
```

This requires Python 3.11+ and no board. The example uses 18 instructions
on core 1. Change the four bytes in a copy of the JSON file and set
the first word to their count. The [guide](../docs/host-driver.md#load-a-different-program)
also shows how to check a generated SPI program and its data, then load
them using a Linux GPIO host. No RTL changes are needed.

## What happened during reload

The [driver](../tools/spi_host.py) sent 161 requests through the wrapper
pins at a simulated 20 MHz system clock. The test checked the minimum
eight-tick intervals for SCK and chip select.

| Condition | Observation |
| --- | --- |
| Interrupted INFO response | After 39 bytes, READY stayed high. A new 40-byte fetch returned the original reply without repeating INFO. |
| Old application still running | Core 1 held GPIO 0 high. Its two-word outgoing queue was full. The third send failed at PC 3. The monitor also detected a missing response. |
| Both cores stopped | The host saved the fault, monitor violation and FIFO counts before clearing them. It released the old ownership masks. |
| Fresh dual-core start | Core 0 took GPIO 0 and drove it low in open-drain mode. Core 1 counted the bits of `01 ff aa 55`. |
| Final readback | Data word 255 contained 17. The next 15 words after the input were zero. The old queue and records were clear. STOP released GPIO 0. |

The driver checks upload progress and the whole-image CRC, then writes
and reads every data word in each selected bank before START.
[Fault injection](../tests/test_spi_host.py) altered the second core's
reported upload CRC or data. In both cases the driver left both cores
stopped. A warm reload affects both cores even when only one image is
supplied. BEGIN invalidates the selected image. A hardware reset discards
the saved records on the device.

## Limits and next step

The [local regression](../reports/day25_regression.json) passed 276 Python
tests, nine wrapper pin tests and three ten-step formal checks. All ten
monitor comparisons matched across 68,278 samples. The three deliberate
failures produced their expected diagnostics.

AI assisted with the implementation, tests and documentation. The
[wrapper test](../test/host_driver.py) uses independent expectations for
the wire lengths, pin timing, fault fields and final result. The [Linux
adapter tests](../tests/test_linux_gpio.py) check line setup, reset and
cleanup using a fake GPIO library. A real host board, voltage compatibility,
pad timing, FPGA and silicon remain unverified. The production RTL and
existing firmware images are unchanged.

Next, extend the bounded proofs to GPIO ownership and wait deadlines.

[Previous day](Day24.md) · [Daily index](README.md) · [Next day](Day26.md)
