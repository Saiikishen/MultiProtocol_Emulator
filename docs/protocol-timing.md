# When does the firmware finish a byte?

The [Day 28 cycle model](../tools/protocol_timing.py) ran each firmware
profile alone and alongside an active peer. **None of the measured
completion ticks changed.** The largest delay came from the I2C target.
By holding SCL low until each deadline, it added **14,280 ticks (714 µs)**
to one four-byte transaction. A further tick on the final release caused
a timeout after both counters already showed complete data.

[Measured results](../reports/day28_protocol_timing.json) · [Independent timing checks](../tests/test_protocol_timing.py)

## How to read the measurements

At 20 MHz one tick takes 50 ns. Tick 0 is the first instruction fetch
with firmware and data already loaded. The duration includes that fetch
and the final HALT. Divide the payload byte count by this duration for
the effective rate. Firmware execution excludes SPI host upload,
status polling, readback and time between runs.

**Service gap** means the interval between consecutive completed bytes.
The table separates the first completion from later gaps. The spread
between shortest and longest gaps includes deliberate changes of phase
such as a repeated START. A constant gap gives zero measured jitter
even when every bit is stretched by the same amount.

| Workload | First completion tick | Gap range in ticks | Start through HALT in ticks | Payload B/s |
| --- | ---: | ---: | ---: | ---: |
| UART TX, 115200 8E1 | 2,089 | 1,914 | 15,488 | 10,331 |
| UART RX, −2% | 2,054 | 1,948–1,949 | 15,700 | 10,191 |
| UART RX, nominal | 2,054 | 1,909–1,910 | 15,428 | 10,371 |
| UART RX, +2% | 2,054 | 1,872–1,873 | 15,165 | 10,551 |
| GPIO SPI, 200 kHz, modes 0 and 2 | 866 | 800 | 6,610 | 24,206 |
| GPIO SPI, 200 kHz, modes 1 and 3 | 914 | 800 | 6,608 | 24,213 |
| GPIO SPI, 250 kHz, modes 0 and 2 | 716 | 640 | 5,320 | 30,075 |
| GPIO SPI, 250 kHz, modes 1 and 3 | 754 | 640 | 5,318 | 30,086 |
| I2C, no stretch | 3,871 | 1,800–3,894 | 11,665 | 6,858 |
| I2C, alternating 0 and 255 ticks | 6,166 | 2,820–6,444 | 18,805 | 4,254 |
| I2C, every release delayed 255 ticks | 8,461 | 4,095–8,739 | 25,945 | 3,083 |

UART and SPI rates count eight bytes per direction. I2C counts two
writes plus two reads and excludes address bytes. Completions refer to
the firmware and wire events below. Reading private RAM through the
host requires a stopped core.

## Which deadlines matter?

- **[UART](uart.md).** TX drives one idle bit then eleven 174-tick cells
  per frame. Each full stop bit ends at the next START or final release.
  Every driven tick is checked against the serialized payload. An
  independent fractional RX source begins at tick 211. Across the
  three source rates, the receiver published every count 1,843 ticks
  after that frame's synchronized START. The shortest observed interframe
  interval was 1,872 ticks, leaving 29 ticks from count publication to
  the next START in that case. RX samples the stop bit near its center
  and can halt before the external stop cell ends.
- **[GPIO SPI](spi-controller.md).** Each byte takes 16 SCK edges,
  spaced 50 or 40 ticks apart. The paths across a byte boundary cost
  39 ticks before the programmed delay, leaving one tick at the fastest
  tested setting. Select setup and hold reserve 63 and 57 ticks. The
  [target](../emulator/spi_target.py) checks every transition and both
  payloads are compared with the input data. Each completion is a store
  to the receive count in word 255. The eight-byte transfer at 250 kHz
  reaches 31,250 B/s per direction between stores. Startup and shutdown
  reduce the burst rate as shown above.
- **[I2C](i2c-controller.md).** The [target](../emulator/i2c_target.py)
  receives two bytes at address `0x50`, then returns two bytes after
  repeated START. Stores to words 253 and 254 publish completed bytes.
  Nine clocks per byte at 100 ticks low and 100 high give 1,800 ticks
  between ordinary completions. The longer middle gap also covers
  repeated START, a second address and the change to receive firmware.

## Cumulative I2C blocking

Two addresses and four payload bytes need 54 clocks including ACKs.
Repeated START and STOP each require an extra SCL release. The bench
holds SCL low independently on all 56 releases before feeding the
resolved lines through two input stages. It checks every low interval
and, for successful transactions, every high interval and START guard.
With the 256-tick WAIT, a 255-tick extension succeeds exactly on the
deadline. The maximum added blocking from these 56 successful SCL
waits is therefore `56 × 255 = 14,280` ticks for this workload.
The alternating case adds exactly half that delay.

For the failure trial the first 55 releases still incurred 255 ticks
each. Firmware published the last byte at tick 25,390 and released
SCL for STOP at 25,474. The final extension of 256 ticks caused
`WAIT_TIMEOUT` at 25,732 and HALT at 25,850 with result 3.
**Check result word 255 before treating the transaction as successful.**
Both data counts were already two. A timeout during STOP leaves the
external device's state uncertain.

## Reproduce and interpret

```sh
python3 tools/protocol_timing.py --output reports/local/day28/protocol_timing.json
cmp reports/day28_protocol_timing.json reports/local/day28/protocol_timing.json
python3 -m unittest discover -s tests -p 'test_protocol_timing.py' -v
```

The 31 runs comprise one UART TX baseline, three RX baselines, three
duplex trials, eight SPI settings each run twice and four I2C schedules
each run twice. The SPI and I2C peer executes the existing
[bit counter](../firmware/examples/bit_count.asm) over 254 bytes.
It must still be running when the controller stops, then finish with
the correct count. The tool compares every controller output and enable
tick against the isolated run. UART uses each opposite direction as
the peer and requires the same byte timing and halts.

These are finite digital tests of specific firmware settings. RX uses
already synchronized samples. SPI and I2C model two input registers.
The runs exclude electrical delay, continuous host servicing, monitor
traffic and mailbox contention. They establish neither a physical speed
limit nor the worst case for arbitrary program images or stalled devices.
