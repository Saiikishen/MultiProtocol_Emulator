## How it works

Two programmable engines share a clock and a timestamp counter. Each engine
has eight 16-bit registers, 256 instruction words and 256 data words in one
private IHP SRAM. Programs can sample inputs, drive owned pins, wait for a
level with a timeout and capture a first-failure record. The engines exchange
16-bit words through two directional FIFOs, each two words deep. SEND and RECV
have bounded waits. Both engines can start on the same clock edge. A timing
monitor observes two synchronized inputs and saves the first pulse width,
response interval or missing event that violates its settings. The initial
clock target is 20 MHz.

## How to test

Set host CS high and SCK low, assert reset, then release reset with the system
clock running. Use SPI mode 0, MSB first. Keep SCK high and low for at least
eight system clock periods each. Allow the same interval for CS setup, hold
and the gap between transfers.

Read INFO, configure disjoint pin masks and load each engine with BEGIN,
contiguous WRITE_PROGRAM chunks and COMMIT with the complete image CRC.
Initialize any data the programs will read. Queued words survive a program
reload. Use CLEAR_MAILBOXES with both engines stopped before an unrelated run.
Start the engines with START_BOTH.
After each request, wait for READY and fetch the response in a separate transfer
of exactly 40 zero bytes. Reset or deselection requires a fresh upload.

The repository test in test/test.py loads two programs through the SPI pins.
GPIO 0 drives high and GPIO 7 drives low together. Engine 1 sends sample
0x005A to engine 0 and stores its reply 0xBEB5. MAILBOX_STATUS reports one
queued completion token from engine 0. Stopping engine 1 releases GPIO 7.
The test reads both words from its SRAM while engine 0 keeps driving GPIO 0.
It then loads a short program on engine 1 that tries to send a third word
to a full queue. After the program consumes the completion token, the live
counts are 0 and 2. READ_SNAPSHOT_EXT (0x42) still reports 1 and 2 from the
failure edge. The original READ_SNAPSHOT (0x40) returns the same first 12 bytes.

The UART test loads 8E1 firmware with 174 clocks per bit at 20 MHz. Engine 0
sends five bytes on GPIO 0. Engine 1 receives five different bytes on GPIO 1.
An inverted parity bit on the second byte sets bit 8 in the second receive
record. The next three records must be clean. The host reads the completed
records from data addresses 1 through 5 after engine 1 stops.

The SPI controller test programs engine 0 through the dedicated host pins.
For each mode from 0 to 3 it sends 96 03 81 hexadecimal, most significant
bit first. Connect GPIO 0 to SCK, GPIO 1 to MOSI, GPIO 2 to MISO and
GPIO 3 to active-low chip select. The test target returns 42 D9 17
hexadecimal. Read the three received words at addresses 1 through 3 and
the completed byte count at address 255 after the transfer.

The I2C controller test sets both ownership and open-drain masks to 0x03.
GPIO 0 is SCL and GPIO 1 is SDA. The program writes 0x23 to address 0x50,
issues a repeated START and reads 0xA5 and 0x5A. A target holds SCL low
for 37 extra ticks during the fifth clock. With a 20 MHz system clock,
each unstretched data clock takes 10 microseconds. After HALT, read the
two bytes at words 128 and 129. Words 253 through 255 should hold 1, 2
and 0 for acknowledged writes, completed reads and the result code.

The same test repeats the read with the monitor armed. CONFIG_MONITOR
(0x60) selects SCL and SDA and sets a 130-tick upper limit on SCL low.
ARM_MONITOR (0x61) enables observation. READ_MONITOR (0x62) should report
a 137-tick low pulse even though both bytes arrived correctly. ACK_MONITOR
(0x63) clears that record and leaves monitoring active.

## External hardware

Connect a mode-0 SPI host to CS, SCK and MOSI on dedicated inputs 0 to 2.
Connect MISO and READY to dedicated outputs 0 and 1. MISO drives zero when
idle, so sharing this wire with another peripheral requires external gating.
Use an external pull-up on the GPIO chip select while the controller is
stopped. Use pull-ups for open-drain lanes. Avoid driving a lane externally
while an engine drives it.
