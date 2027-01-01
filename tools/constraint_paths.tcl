# Read the live project constraints against the pinned routed netlist.
set_cmd_units -time ns -capacitance pF -current mA -voltage V -resistance kOhm -distance um
set corner $::env(CORNER)
define_corners $corner
foreach key {LOGIC IO SRAM} {read_liberty -corner $corner $::env($key)}
read_verilog $::env(NETLIST)
link_design tt_um_saiikishen_mpe
read_sdc $::env(SDC)
read_spef $::env(SPEF)
report_units

proc require {condition message} {
    if {![uplevel 1 [list expr $condition]]} {error $message}
}
require {[llength [all_clocks]] == 1} "Expected a single clock"
set clock [lindex [all_clocks] 0]
set sources [get_property $clock sources]
require {[llength $sources] == 1 && [get_full_name [lindex $sources 0]] eq "clk"} "Expected clk port"
require {[get_property $clock is_propagated] && ![get_property $clock is_virtual]
         && ![get_property $clock is_generated]} "Expected a physical propagated clock"
require {[get_property $clock period] == $::env(CLOCK_PERIOD)} "Wrong clock period"
puts "CLOCK [get_full_name $clock] [get_property $clock period] propagated"
report_parasitic_annotation -report_unannotated
check_setup -verbose
report_check_types -violators -max_slew -max_fanout -max_capacitance -min_pulse_width
report_check_types -min_pulse_width -digits 6

# 'to' can return one worst path for each endpoint. 'from' and 'through'
# need separate queries so that a faster lane cannot mask a missing lane.
proc paths {group args} {
    global delay
    set found [find_timing_paths -path_delay $delay {*}$args]
    require {[llength $found] > 0} "No $delay path in $group"
    foreach path $found {
        set start [get_full_name [get_property $path startpoint]]
        set end [get_full_name [get_property $path endpoint]]
        puts "PATH $delay $group $start $end [get_property $path slack]"
    }
}

set launches [all_registers -clock_pins]
set captures [all_registers -data_pins]
set resets [all_registers -async_pins]
foreach delay {max min} {
    report_worst_slack -$delay -digits 8
    foreach port [get_ports {ui_in[0] ui_in[1] ui_in[2] uio_in[*]}] {
        paths sampled -from $port -to $captures
    }
    foreach port [get_ports {ena rst_n}] {
        paths release -from $port -to $resets
        paths gate_[get_full_name $port] -from $port -to [all_outputs] -group_path_count 24
    }
    paths cs_to_miso -from [get_ports {ui_in[0]}] -to [get_ports {uo_out[0]}]
    paths clocked_outputs -from $launches -to [all_outputs] -group_path_count 24
    foreach bank {0 1} {
        set cell system_i.engines.memory.bank$bank.sram
        set inputs [get_pins [list $cell/A_ADDR* $cell/A_DIN* $cell/A_BM* $cell/A_MEN $cell/A_WEN $cell/A_REN]]
        paths capture$bank -to $inputs -group_path_count [llength $inputs]
        foreach pin [get_pins $cell/A_DOUT*] {
            paths read$bank -through $pin
        }
    }
}
puts "DONE $corner"
