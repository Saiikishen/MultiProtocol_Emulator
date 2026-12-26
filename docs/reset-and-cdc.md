# Reset and asynchronous input review

The design has one system clock. Two-stage synchronizers handle eleven input
bits and reset release. The [serial test](../test/host/tb_host.v) checks the
digital behavior. The timing measurements below apply to the archived Day 11
layout at 20 MHz.

## What happens at each edge

- **Reset and enable.** In [mpe_system](../src/mpe_system.v), either `rst_n=0`
  or `ena=0` asynchronously clears the two release flops and forces GPIO data,
  output enables, READY and MISO low. Keep CS high and SCK low during reset.
  Once both controls are high, the first clock shifts a one into stage 0.
  The second raises `system_rst_n` after that edge. The third advances the
  timestamp from zero to one. Both reset sources clear monitor settings,
  arming, pending measurements and all three records. Reload programs,
  initialize data and configure the monitor again. Reset invalidates
  images without erasing SRAM.
- **Reset lint review.** Stage 0 feeds only stage 1. Stage 1 drives the
  internal asynchronous reset tree. The vector-level `SYNCASYNCNET` warning
  groups these distinct roles. Recheck the fanout if either stage changes.
- **GPIO.** Each input goes through `pin_meta` and `pin_sync`. A change
  first sampled on edge N reaches `pin_sync` just after N+1. Both cores
  and the [monitor](monitor-integration.md) consume it at N+2. The
  monitor adds no synchronizer or clock domain. Independent
  synchronizers cannot guarantee a coherent byte when several pins change
  together. Hold bus data stable around the sampling event.
- **SPI.** [mpe_spi_link](../src/mpe_spi_link.v) detects edges only after
  synchronizing CS and SCK and samples the second MOSI stage. Raw CS also
  gates MISO to zero when deselected. Follow the [eight-tick timing
  contract](spi-link.md#serial-timing-and-synchronization) for pulse widths,
  CS and MOSI. At 20 MHz, eight ticks take 400 ns.

Run `python3 tools/run_host_rtl.py --offline` with cached SRAM models, or
omit `--offline` on first use. The `asynchronous_reset_release_and_gpio_sampling`
scenario asserts each reset source between clock edges. It releases each
source 1 ps before and 1 ps after a rising edge in separate trials. It
checks immediate clearing, exact release latency, the first active ticks
and both GPIO samples across a change from `0xa5` to `0x5a`. The existing
SPI phase sweep exercises transfers on both sides of a sampling edge.
The [monitor tests](../test/host/monitor_checks.vh) check that capture
coincides with two GPIO waits resolving and that disable clears the
record asynchronously.
The offsets separate simulator events. They do not measure a physical
setup or hold interval.

## Routed timing evidence

The source is [build 50765913625, commit bc4b02b](https://github.com/Saiikishen/MultiProtocol_Emulator/actions/runs/50765913625).
OpenSTA used the post-fill netlist, nominal extracted RC and the
[project constraints](../src/mpe.sdc) with a 50 ns period, 0.25 ns clock
uncertainty and a 0–10 ns I/O delay budget. Each number is the minimum
reported slack across fast, typical and slow libraries. The fast logic
model uses −40 °C and the available fast SRAM model uses −55 °C.

| Path | Hold or removal (ps) | Setup or recovery (ns) |
| --- | ---: | ---: |
| CS input to first stage | 386.064 | 37.290 |
| SCK input to first stage | 175.077 | 37.854 |
| MOSI input to first stage | 319.338 | 37.490 |
| GPIO inputs to first stage, eight lanes | 409.275 | 36.593 |
| CS between stages | 147.808 | 48.569 |
| SCK between stages | 109.403 | 48.671 |
| MOSI between stages | 112.422 | 48.663 |
| GPIO between stages, eight lanes | 105.714 | 48.625 |
| Reset release between stages | 108.373 | 48.674 |
| Reset and enable to asynchronous release pins | 187.808 | 37.954 |
| Released reset to downstream asynchronous pins | 623.999 | 44.093 |

The final two rows measure removal and recovery. Grouped minima can come
from different lanes. The smallest interstage hold slack is on GPIO 1.
The [whole-design minimum](../reports/day11_gds_repair.json) is 81.014 ps
on a different path. The twelve register pairs span 13.92–46.92 µm in
Manhattan distance between placed cell origins in the final DEF. GPIO 3
has the largest separation. Use the extracted delays for timing.

## Recheck the archived layout

Use the `GDS_logs` artifact, the image and PDK in the [repair
report](../reports/day11_gds_repair.json) and the corresponding library
files listed in `57-openroad-stapostpnr` for each corner. Load the post-fill
`54-openroad-fillinsertion/*.nl.v` in OpenSTA, link `tt_um_saiikishen_mpe`,
set `::env(CLOCK_PERIOD)` to 50, read `src/mpe.sdc` and load
`56-openroad-rcx/nom/*.spef`. Run the following for **this layout only**.
If placement or synthesis changes, trace the input and reset paths again
in the new netlist before using any cell names.

```tcl
set first  {_34927_ _34925_ _34923_ _34969_ _34970_ _34971_ _34972_ _34973_ _34974_ _34975_ _34976_}
set second {_34928_ _34926_ _34924_ _34929_ _34930_ _34931_ _34932_ _34933_ _34934_ _34935_ _34936_}
set inputs {ui_in[0] ui_in[1] ui_in[2] uio_in[0] uio_in[1] uio_in[2] uio_in[3] uio_in[4] uio_in[5] uio_in[6] uio_in[7]}
foreach kind {min max} {
    foreach port $inputs a $first b $second {
        report_checks -from [get_ports $port] -to [get_pins $a/D] -path_delay $kind -digits 6
        report_checks -from [get_cells $a] -to [get_pins $b/D] -path_delay $kind -digits 6
    }
    foreach port {rst_n ena} {
        foreach stage {_34977_ _34978_} {
            report_checks -from [get_ports $port] -to [get_pins $stage/RESET_B] -path_delay $kind -digits 6
        }
    }
    report_checks -from [get_cells _34977_] -to [get_pins _34978_/D] -path_delay $kind -digits 6
    report_checks -from [get_cells _34978_] -to [all_registers -async_pins] -path_delay $kind -digits 6
}
```

Expect 56 timing reports per corner and 168 total, all with positive slack.
Missing paths require investigation. The I/O delays model a synchronous
budget. Arbitrary external edges can still enter a sampling aperture.
The review leaves pad and board delays, actual SPI rate, short asynchronous
pulses and metastability probability uncharacterized.
