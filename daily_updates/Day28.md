# Day 28 · How long can the peer keep us waiting?

1 January 2027

**An eight-tick timeout let the receiver start 19 ticks late. At 20 ticks
late, the third SEND failed.** The first two sends filled the queue. The
receiver took the oldest word on the third sender's deadline, but the
freed slot only became visible on the following tick. At 20 MHz that
one tick is 50 ns.

[Mailbox timing](../docs/mailbox-timing.md) · [Protocol service gaps](../docs/protocol-timing.md) · [Host timing](../docs/host-timing.md)

## What determines throughput?

We used three distinct tests. The mailbox bench watches the two RTL
cores directly. The SPI host test drives only wrapper pins. The protocol
tests run existing firmware in the cycle model with simulated peers.
Each test uses a 20 MHz system clock.

| Measurement | Result | Conditions |
| --- | ---: | --- |
| Day 21 stream | 1,000,000 words/s each way | Sequence checks, RAM stores and GPIO markers |
| Duplex mailbox loop | 4,923,077 words/s each way | Four repeating 16-bit values, 64 exchanges per block |
| Same loop, four extra ticks on core 1 | 2,480,620 words/s each way | Both cores completed all 2,048 exchanges |
| SPI STATUS | 330.4 µs per call | 1.25 MHz dedicated SPI, six calls in each of four workloads |
| Full 32-byte host read / write | 96,038 / 59,480 B/s | Core 0 stopped, core 1 either idle or running |

A sender offering a word every six ticks to a receiver scheduled every
20 ticks accumulated **3,532 ticks of waiting** over 256 words. The
largest delay from SEND issue to RECV was 57 ticks. Reversing those
rates gave the same throughput, but the receiver accumulated 3,571 ticks
of waiting. The [55-case sweep](../reports/day28_mailbox_timing.json)
separates wait time, queue residence and delivery time.

The [host test](../reports/day28_host_timing.json) made 48 measured calls.
STATUS timing stayed constant as peer activity changed. A running target
rejected private RAM transfers. The rejected write still occupied the
host link for 535.6 µs. The measured GPIO period increased from 12 to
28 ticks when one core added a 16-tick delay to its exchange loop.

## Which work has a deadline?

- **UART** published the receive count 1,843 ticks after each synchronized
  START. At the fastest tested input, only 29 ticks remained before
  the next frame began.
- **GPIO SPI** needed a clock edge every 40 ticks at 250 kHz. One
  measured host STATUS call occupied 6,608 ticks, enough for more
  than ten SPI bytes at the steady byte rate.
- **I2C** tolerated 255 extra ticks on each of 56 SCL releases. This
  added 714 µs in total. A single extra tick at STOP triggered a timeout
  after the byte counters reached their targets. Read the final result
  before accepting the transaction.

These are the largest delays and rates observed for the tested
[firmware profiles](../reports/day28_protocol_timing.json). They exclude
Linux scheduling delays, electrical effects and board measurements.
Custom programs and a host that stops servicing requests can introduce
longer delays.

## How we checked the results

AI assisted with the programs, benches and reports. The original stream
schedule, the two-slot readiness rule and the SPI frame lengths supply
independent timing expectations. The model and RTL matched every one of
38,802 mailbox events. The RTL bench checked FIFO depths 271,692 times.
All 31 protocol simulations matched the expected timing and payloads,
including the deliberate I2C timeout. See the [regression guide](../docs/regression.md)
for setup and the individual measurement pages for short rerun commands.

The [full local regression](../reports/day28_regression.json) passed
310 Python tests, ten wrapper tests and five formal checks. The solver
caught both deliberate RTL errors. The first run exposed a filename
collision between the host timing simulation and the report checker.
The runner now saves the two logs separately. A clean rerun reproduced
all four pin reports byte for byte. The hardware design and protocol
firmware are unchanged.

## Next step

Both cores can fill their outgoing FIFOs, time out on a third SEND and
halt with four words still queued. Day 29 will test a firmware policy
that services incoming work and limits retries. The [checklist](../docs/project-status.md#performance-and-overload-verification)
keeps recovery, long overload runs and forward progress open.

[Previous day](Day27.md) · [Daily index](README.md)
