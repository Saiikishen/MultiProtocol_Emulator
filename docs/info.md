## How it works

Two programmable engines share a clock and a timestamp counter. Each engine
has eight 16-bit registers, 256 instruction words and 256 data words in one
private IHP SRAM. Programs can sample inputs, drive owned pins, wait for a
level with a timeout and capture a first-failure record. Both engines can start
on the same clock edge. The 20 MHz clock is the initial design target.

## How to test

Set host CS high and SCK low, assert reset, then release reset with the system
clock running. Use SPI mode 0, MSB first. Keep SCK high and low for at least
eight system clock periods each. Allow the same interval for CS setup, hold
and the gap between transfers.

Read INFO, configure disjoint pin masks and load each engine with BEGIN,
contiguous WRITE_PROGRAM chunks and COMMIT with the complete image CRC.
Initialize any data the programs will read. Start the engines with START_BOTH.
After each request, wait for READY and fetch the response in a separate transfer
of exactly 40 zero bytes. Reset or deselection requires a fresh upload.

The repository test in test/test.py loads two programs through the SPI pins.
GPIO 0 drives high and GPIO 7 drives low together. Stopping engine 1 releases
GPIO 7 while engine 0 keeps driving. The test reads the input sample stored
in engine 1's SRAM over SPI.

## External hardware

Connect a mode-0 SPI host to CS, SCK and MOSI on dedicated inputs 0 to 2.
Connect MISO and READY to dedicated outputs 0 and 1. MISO drives zero when
idle, so sharing this wire with another peripheral requires external gating.
Use external pull-ups for open-drain lanes. Avoid driving a lane externally
while an engine drives it.
