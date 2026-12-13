# SPDX-License-Identifier: Apache-2.0
# Shared PnR and extracted STA budget for the 8x4 feasibility run.
# Every sequential block, including both SRAMs, is clocked by clk.
# External SCK is oversampled data. Keep all input paths visible to STA.
# External phase, reset release and metastability still need CDC review.
set sysclk [get_ports clk]
create_clock -name clk -period $::env(CLOCK_PERIOD) $sysclk
set clock [get_clocks clk]
set inputs [get_ports {ena rst_n ui_in[*] uio_in[*]}]

# Budget up to 20% of the period in each direction. A zero minimum covers
# the earliest arriving external transition and requires zero output hold.
set budget [expr {0.20 * $::env(CLOCK_PERIOD)}]
set_input_delay -clock $clock -max $budget $inputs
set_input_delay -clock $clock -min 0 $inputs
set_output_delay -clock $clock -max $budget [all_outputs]
set_output_delay -clock $clock -min 0 [all_outputs]
set_driving_cell -lib_cell sg13cmos5l_buf_4 -pin X [all_inputs]
set_load 0.006 [all_outputs]
set_clock_uncertainty 0.25 $clock
set_clock_transition 0.15 $clock
set_max_fanout 10 [current_design]
set_timing_derate -early 0.95
set_timing_derate -late 1.05
if {[info exists ::env(OPENLANE_SDC_IDEAL_CLOCKS)] && $::env(OPENLANE_SDC_IDEAL_CLOCKS)} {
    unset_propagated_clock [all_clocks]
} else {
    set_propagated_clock [all_clocks]
}
