# SPDX-License-Identifier: Apache-2.0
# Replay only global routing on the Day 7 post-CTS database from run 49122704203.
set corner nom_typ_1p20V_25C
define_corners $corner
foreach lib {
    sg13cmos5l_stdcell_typ_1p20V_25C.lib
    sg13cmos5l_io_typ_1p2V_3p3V_25C.lib
    RM_IHPSG13_1P_512x32_c2_bm_bist_typ_1p20V_25C.lib
} {
    read_liberty -corner $corner $lib
}
read_db 38.odb
set ::env(CLOCK_PERIOD) 50
read_sdc mpe.sdc
set_propagated_clock [all_clocks]
set_routing_layers -signal Metal2-Metal4 -clock Metal2-Metal4
# Preserve the order used by LibreLane 3.1.0rc1's set_layer_adjustments.tcl.
set_global_routing_layer_adjustment * 0.30
foreach layer {Metal1 Metal2 Metal3 Metal4 TopMetal1} {
    set_global_routing_layer_adjustment $layer 0.0
}
set_macro_extension 0
# OpenROAD saves the 2-D congestion markers before raising GRT-0116.
global_route -congestion_iterations 50 -verbose -congestion_report_file congestion.rpt
