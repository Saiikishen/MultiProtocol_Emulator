# SPDX-License-Identifier: Apache-2.0
# Run tools/run_monitor_area.py first. See docs/monitor-integration.md for library paths.
# MAP_VARIANT=integrated MAP_CORNER=typ sta -no_init -exit tools/monitor_timing.tcl
set variant $::env(MAP_VARIANT)
set corner $::env(MAP_CORNER)
if {$variant ni {day17 integrated}} { error "Unexpected MAP_VARIANT" }
switch -- $corner {
    typ  { set logic typ_1p20V_25C; set memory typ_1p20V_25C }
    fast { set logic fast_1p32V_m40C; set memory fast_1p32V_m55C }
    slow { set logic slow_1p08V_125C; set memory slow_1p08V_125C }
    default { error "Unexpected MAP_CORNER" }
}
set map reports/local/monitor-area/$variant/reports/local/day7-audit/gate_level_netlist.v
puts "DAY18_STA variant=$variant corner=$corner logic=$logic memory=$memory period_ns=50 ideal_clk=1"
set stdcell reports/local/day8
set sram reports/local/day8
if {[info exists ::env(STDCELL_LIB_DIR)]} {set stdcell $::env(STDCELL_LIB_DIR)}
if {[info exists ::env(SRAM_LIB_DIR)]} {set sram $::env(SRAM_LIB_DIR)}
read_liberty $stdcell/sg13cmos5l_stdcell_$logic.lib
read_liberty $sram/RM_IHPSG13_1P_512x32_c2_bm_bist_$memory.lib
read_verilog $map
link_design tt_um_saiikishen_mpe
set ::env(CLOCK_PERIOD) 50
set ::env(OPENLANE_SDC_IDEAL_CLOCKS) 1
read_sdc src/mpe.sdc
check_setup -verbose
puts "DAY18_TOP"
report_worst_slack -max -digits 6
report_worst_slack -min -digits 6
foreach delay {max min} {
    puts "DAY18_PATH all $delay"
    report_checks -path_delay $delay -group_path_count 1 -digits 6 -fields {net slew cap fanout}
    puts "DAY18_PATH register_data $delay"
    report_checks -to [all_registers -data_pins] -path_delay $delay -group_path_count 1 -digits 6 -fields {net slew cap fanout}
}
if {$variant eq "integrated"} {
    # write_verilog renames anonymous cells even though Q aliases are preserved.
    # Use exact D and CLK instance pins to avoid escaped hierarchies in get_nets.
    set fd [open $map r]
    set records {}
    set sync {}
    set ff {}
    while {[gets $fd line] >= 0} {
        if {[regexp {^\s*sg13cmos5l_dfrbpq_1\s+(\S+)\s+\(} $line -> instance]} {
            set ff $instance
        } elseif {$ff ne "" && [regexp {^\s*\.Q\(\\system_i\.monitor_i\.first_violation\.record_} $line]} {
            lappend records $ff/D
        } elseif {$ff ne "" && [regexp {^\s*\.Q\(\\system_i\.pin_sync\s} $line]} {
            lappend sync $ff/CLK
        } elseif {[regexp {^\s*\);} $line]} {
            set ff {}
        }
    }
    close $fd
    set dst [get_pins $records]
    set src [get_pins $sync]
    puts "DAY18_PINS record=[llength $dst] synchronized=[llength $src]"
    if {[llength $dst] != 109 || [llength $src] != 8} { error "Missing monitor pins" }
    foreach delay {max min} {
        puts "DAY18_PATH to_record $delay"
        report_checks -to $dst -path_delay $delay -group_path_count 1 -digits 6 -fields {net slew cap fanout}
        puts "DAY18_PATH pin_sync_to_record $delay"
        report_checks -from $src -to $dst -path_delay $delay -group_path_count 1 -digits 6 -fields {net slew cap fanout}
    }
}
puts "DAY18_STA_DONE $variant $corner"
