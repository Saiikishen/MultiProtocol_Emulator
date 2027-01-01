# Day 28 · How much time does a host command take?

The [pin test](../test/host_timing.py) runs the [Linux SPI driver](../tools/spi_host.py)
against the wrapper RTL and functional SRAM models. It substitutes simulated
pins and a fixed 400 ns delay for Linux GPIO operations. At 20 MHz each
system tick lasts 50 ns. Eight ticks per half-period give a 1.25 MHz host
SCK. This port is independent of the [firmware SPI controller](spi-controller.md).

**A STATUS read took 330.4 µs in all four workloads.** Six consecutive
reads took 1.9824 ms. The five gaps between returned chip timestamps
matched the measured call intervals in every workload.

## Wire cost and blocking

Each workload issues six STATUS requests, three 16-word writes and three
16-word reads to core 0 without extra gaps. The
[measurements](../reports/day28_host_timing.json) include driver idle time,
request framing, READY polling, an exact 40-byte fetch and final idle.
The three distinct 32-byte blocks must read back exactly when the target
is stopped. A running target returns `CORE_RUNNING` for both data commands.

| Request | Target | Request bytes | CS gap in ticks | Call ticks | Time in µs | Useful bytes/s |
| --- | --- | ---: | ---: | ---: | ---: | ---: |
| STATUS | Either | 11 | 48 | 6,608 | 330.4 | 72,639 |
| WRITE_DATA | Stopped | 43 | 104 | 10,760 | 538.0 | 59,480 |
| READ_DATA | Stopped | 11 | 104 | 6,664 | 333.2 | 96,038 |
| WRITE_DATA | Running | 43 | 56 | 10,712 | 535.6 | 0 |
| READ_DATA | Running | 11 | 24 | 6,584 | 329.2 | 0 |

The gap runs from request CS release to fetch CS assertion. It includes
the required idle interval and the driver's eight-tick polling granularity.
The measured gap therefore cannot locate the exact READY edge. Each byte
costs 128 ticks on the wire. The checker requires
`128 × (request bytes + 40) + 32 + gap` ticks per call. The extra 32
ticks cover initial idle, two final low-clock holds and final idle.

The host permits one outstanding command. A STATUS read queued behind
one whole successful write would take 868.4 µs from the start of that
write, calculated from the two call durations. The fixed fetch alone
costs 256 µs for its 320 bits. Rates count 24 useful bytes per STATUS
or 32 per successful data transfer. A rejected request consumes wire
time even though it delivers no data.

## Peer activity during the 48 measured calls

| Workload | Core 0 | Core 1 | GPIO 1 rises | Period in ticks | Inferred word pairs/s |
| --- | --- | --- | ---: | ---: | ---: |
| Idle | Stopped | Stopped | 0 | — | — |
| Peer only | Stopped | GPIO loop | 5,745 | 16 | — |
| Balanced | Exchange | Exchange | 7,628 | 12 | 1,666,667 |
| Uneven | Exchange | Exchange with 16 extra ticks | 3,269 | 28 | 714,286 |

Each exchange loop raises its pin, sends one word, receives one word,
lowers the pin, sleeps and branches. SEND and RECV each have a 128-tick
wait limit. One pair means one word in each direction. The inferred rate uses
the measured core 1 period and one completed exchange per iteration. We
checked the running flags and absence of latched faults on both cores.
The test observes GPIO 1 and the host responses. It does not inspect
internal FIFO contents or check mailbox payload order.

The measured windows lasted 4.596 ms with core 0 stopped and 4.5768 ms
with both running. All observed peer periods were constant. Within each
command type and result, maximum minus minimum call duration was zero.
The peer-only and idle cases gave identical data rates. These are finite
back-to-back bursts at one clock and polling schedule. The rates exclude
setup, upload, Linux scheduling, board delays and retries. Longer service
gaps can occur if the host delays a fetch. See the [SPI contract](spi-link.md).

## Reproduce the pin test

Use the Linux environment from the [regression guide](regression.md).
From the repository root, run the following commands with cached SRAM
models. Omit `--offline` to fetch the two pinned models on the first run.

```sh
python3 tools/host_timing.py --offline --output reports/local/day28-host/timing.json
cmp reports/day28_host_timing.json reports/local/day28-host/timing.json
python3 -m unittest discover -s tests -p 'test_host_timing.py'
```

The [runner](../tools/host_timing.py) prints a fresh simulation log path.
Pass `--rtl-log PATH` in place of `--offline` to recheck the saved log.
The [negative tests](../tests/test_host_timing.py) cover missing workloads,
incorrect status or framing, inconsistent times, delayed polls and peer
pulse changes.
