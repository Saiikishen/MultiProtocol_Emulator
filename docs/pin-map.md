# Proposed emulator pin map v0.1

28 November 2026. This is the proposed interface for the emulator RTL. The
current `src/project.v` is still the adder baseline, so `info.yaml` deliberately
continues to describe the actual adder pins. Change both together when the
emulator wrapper is implemented.

Update, 12 December: the standalone [Day 6 system](../src/mpe_system.v) exposes
`host_cs_n`, `host_sck`, `host_mosi`, `host_miso`, `host_ready` and
`pins_in/out/oe` corresponding to this proposal. Its serial path and both cores
are functionally integrated. The actual Tiny Tapeout wrapper/source manifest
and physical SRAM build are still pending, so the adder's metadata stays intact.

| Tiny Tapeout port | Proposed function | Direction at the chip |
| --- | --- | --- |
| `ui_in[0]` | `HOST_CS_N`, active-low host selection | Input |
| `ui_in[1]` | `HOST_SCK`, host SPI clock | Input |
| `ui_in[2]` | `HOST_MOSI`, host request data | Input |
| `ui_in[7:3]` | Reserved; connect to zero for this version | Input |
| `uo_out[0]` | `HOST_MISO`, response data, zero when idle | Output |
| `uo_out[1]` | `HOST_READY`, response pending | Output |
| `uo_out[7:2]` | Reserved; drive zero | Output |
| `uio_in/out/oe[7:0]` | Programmable lanes 7..0, direct ISA pin mapping | Bidirectional |
| `clk`, `rst_n`, `ena` | Standard wrapper clock, reset and enable | Dedicated wrapper controls |

The three wrapper controls are separate from the 24 user I/O signals. Host SPI
has dedicated pins; a firmware SPI example uses the programmable lanes.
`uo_out[0]` cannot be tri-stated: use a point-to-point host connection or external
gating before sharing a conventional SPI MISO wire with other devices.

Each driven lane has one owner; both cores can read every input. An open-drain
lane drives only zero or releases its output enable. External pull-ups are
required for I2C. Pin ownership is a configuration constraint, not arbitration
between two drivers.

## Example assignments

These are alternative configurations, not simultaneously implemented protocols.

| Workload | Lanes | Driving ownership |
| --- | --- | --- |
| Full-duplex UART | 0 TX, 1 RX | Core 0 owns `0x01`; core 1 only observes RX |
| I2C sensor plus UART recovery observer | 0 SCL, 1 SDA, 2 UART RX | Sensor core owns `0x03`, open-drain `0x03`; observer owns zero |
| SPI controller | 0 SCLK, 1 MOSI, 2 MISO, 3 CS_N | Controller owns `0x0b` |
| Modbus RTU through external RS-485 transceiver | 0 TX, 1 RX, 2 driver-enable | Protocol core owns `0x05` |

The Day 3 demo only drives lane 0 with the existing UART TX fragment; its second
core computes CRC without owning pins. Full UART RX, SPI, I2C and RTU firmware
remain to be implemented. RS-485 voltage levels and differential signalling
require the external transceiver.

## Reset and timing obligations for RTL

The wrapper must release all programmable output enables during reset and when
disabled. Reset clears host READY and partial transactions, stops both cores and
invalidates their images. It does not promise to erase SRAM bits. After power
loss or deselection/reselection, explicitly reset, configure and reload. Do not
rely on an `ena` transition as a guaranteed retained-state deselection detector.

The Day 6 system implements two-stage lane input synchronization, synchronized
reset release and the serial link synchronizers. Reset or disable immediately
gates outputs safe and invalidates programs, uploads and pending responses;
re-enable requires reconfiguration and reload. Keep CS high/SCK low during that
sequence. The eventual Tiny Tapeout wrapper must preserve these semantics.

The model receives already synchronized lane values and complete host byte
frames. It does not measure pad delay or metastability. The
[serial RTL contract](spi-link.md) requires eight system-clock periods for each
SCK high/low and CS setup/hold/high-gap interval. Digital phase tests check that
contract; physical CDC/reset and extracted timing review remain required before
publishing a supported chip clock or SPI rate.

See the [host command contract](host-interface.md) and
[memory integration gates](memory-plan.md).
