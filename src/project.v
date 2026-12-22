/*
 * Tiny Tapeout template authors (2024). See ATTRIBUTION.md for provenance.
 * SPDX-License-Identifier: Apache-2.0
 * Tiny Tapeout template port declaration adapted for the protocol emulator.
 */
`timescale 1ns/1ps
`default_nettype none

module tt_um_saiikishen_mpe (
    input  wire [7:0] ui_in,
    output wire [7:0] uo_out,
    input  wire [7:0] uio_in,
    output wire [7:0] uio_out,
    output wire [7:0] uio_oe,
    input  wire       ena,
    input  wire       clk,
    input  wire       rst_n
);
    wire host_miso, host_ready;
    mpe_system system_i (
        .clk(clk), .rst_n(rst_n), .ena(ena),
        .host_cs_n(ui_in[0]), .host_sck(ui_in[1]), .host_mosi(ui_in[2]),
        .host_miso(host_miso), .host_ready(host_ready),
        .pins_in(uio_in), .pins_out(uio_out), .pins_oe(uio_oe)
    );
    assign uo_out = {6'b0, host_ready, host_miso};
    wire _unused = &{1'b0, ui_in[7:3]};
endmodule

`default_nettype wire
