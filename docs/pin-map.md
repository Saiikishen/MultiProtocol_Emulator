# Tiny Tapeout emulator pin map v0.1

The [Day 7 fabrication wrapper](../src/project.v) implements the pin map first
proposed on 28 November 2026. It connects the [Day 6 system](../src/mpe_system.v)
to the user port assignments in [info.yaml](../info.yaml). The local
[wrapper test](../test/README.md) exercises this interface using only external
pins. See [Day 7](../daily_updates/Day7.md) for the physical build status and decisions.

| Tiny Tapeout port | Function | Direction at the chip |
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
has dedicated pins. The [SPI controller firmware](spi-controller.md) uses programmable lanes.
`uo_out[0]` cannot be tri-stated: use a point-to-point host connection or external
gating before sharing a conventional SPI MISO wire with other devices.

Each driven lane has one owner; both cores can read every input. An open-drain
lane drives only zero or releases its output enable. External pull-ups are
required for I2C. Pin ownership is a configuration constraint, not arbitration
between two drivers.

## Example assignments

The configurations below reuse the same lanes. Choose one before starting the engines.

| Workload | Lanes | Driving ownership |
| --- | --- | --- |
| Full-duplex UART | 0 TX, 1 RX | Core 0 owns `0x01`; core 1 only observes RX |
| I2C sensor plus UART recovery observer | 0 SCL, 1 SDA, 2 UART RX | Sensor core owns `0x03`, open-drain `0x03`; observer owns zero |
| SPI controller | 0 SCLK, 1 MOSI, 2 MISO, 3 CS_N | Controller owns `0x0b` |
| [I2C controller](i2c-controller.md) | 0 SCL, 1 SDA | Controller owns `0x03`, open-drain `0x03` with both inputs connected to the resolved bus |
| Modbus RTU through external RS-485 transceiver | 0 TX, 1 RX, 2 driver-enable | Protocol core owns `0x05` |

The [D1 UART demo](uart.md) uses the first assignment. The [SPI demo](spi-controller.md)
uses the third. It drives lanes 0, 1 and 3 together and leaves lane 2 as an input.
Use an external pull-up on CS_N to keep the target deselected while outputs
are released. RS-485 requires an external transceiver.

## Reset and timing obligations for RTL

The wrapper passes `rst_n` and `ena` to `mpe_system`. Driving either low
immediately releases the programmable output enables and clears MISO and READY.
It stops both cores and discards image validity, uploads and partial transactions.
The SRAM bits may retain old values. After power loss or re-enable, explicitly
reset, configure, reload and initialize data. Keep CS high and SCK low through
reset release and the required idle interval. Each lane input passes through a
two-register synchronizer. Reset release also takes two clock edges. The serial
link synchronizes CS, SCK and MOSI separately.

The model receives already synchronized lane values and complete host byte
frames. It does not measure pad delay or metastability. The
[serial RTL contract](spi-link.md) requires eight system-clock periods for each
SCK high/low and CS setup/hold/high-gap interval. Digital phase tests check that
contract; physical CDC/reset and extracted timing review remain required before
publishing a supported chip clock or SPI rate.

See the [host command contract](host-interface.md) and
[memory integration gates](memory-plan.md).
