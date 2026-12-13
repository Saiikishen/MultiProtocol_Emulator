// SPDX-License-Identifier: Apache-2.0
// Independent SRAM banks for two cores, with one decoded synchronous host port.
`timescale 1ns/1ps
`default_nettype none

module mpe_dual_memory (
    input  wire        clk,
    input  wire        rst_n,
    input  wire [1:0]  core_running,
    input  wire [1:0]  core_req,
    input  wire [1:0]  core_write,
    input  wire [1:0]  core_data_space,
    input  wire [31:0] core_addr,
    input  wire [63:0] core_wdata,
    output wire [1:0]  core_ack,
    output wire [1:0]  core_error,
    output wire [63:0] core_rdata,

    input  wire        host_req,
    input  wire [1:0]  host_core,
    input  wire        host_write,
    input  wire        host_data_space,
    input  wire [15:0] host_addr,
    input  wire [31:0] host_wdata,
    output wire        host_ack,
    output wire        host_error,
    output wire [31:0] host_rdata
);
    wire [1:0] bank_host_ack;
    wire [1:0] bank_host_error;
    wire [63:0] bank_host_rdata;
    reg invalid_host_core;

    // Invalid selections do not alias to the low bit and never reach a macro.
    always @(posedge clk or negedge rst_n) begin
        if (!rst_n)
            invalid_host_core <= 1'b0;
        else
            invalid_host_core <= host_req && host_core[1];
    end

    // Stable instance names keep the physical placement and power rules
    // independent of synthesis-specific escaping of generate-array indices.
    mpe_core_memory bank0 (
        .clk(clk), .rst_n(rst_n), .core_running(core_running[0]),
        .core_req(core_req[0]), .core_write(core_write[0]),
        .core_data_space(core_data_space[0]),
        .core_addr(core_addr[15:0]), .core_wdata(core_wdata[31:0]),
        .core_ack(core_ack[0]), .core_error(core_error[0]),
        .core_rdata(core_rdata[31:0]),
        .host_req(host_req && host_core == 2'd0),
        .host_write(host_write), .host_data_space(host_data_space),
        .host_addr(host_addr), .host_wdata(host_wdata),
        .host_ack(bank_host_ack[0]), .host_error(bank_host_error[0]),
        .host_rdata(bank_host_rdata[31:0])
    );

    mpe_core_memory bank1 (
        .clk(clk), .rst_n(rst_n), .core_running(core_running[1]),
        .core_req(core_req[1]), .core_write(core_write[1]),
        .core_data_space(core_data_space[1]),
        .core_addr(core_addr[31:16]), .core_wdata(core_wdata[63:32]),
        .core_ack(core_ack[1]), .core_error(core_error[1]),
        .core_rdata(core_rdata[63:32]),
        .host_req(host_req && host_core == 2'd1),
        .host_write(host_write), .host_data_space(host_data_space),
        .host_addr(host_addr), .host_wdata(host_wdata),
        .host_ack(bank_host_ack[1]), .host_error(bank_host_error[1]),
        .host_rdata(bank_host_rdata[63:32])
    );

    assign host_ack = |bank_host_ack;
    assign host_error = invalid_host_core || (|bank_host_error);
    // Each bank drives zero except during its own accepted host read. Only one
    // bank can receive a host request per edge, so no live selector is needed
    // on the response path when the host presents its next request.
    assign host_rdata = bank_host_rdata[31:0] | bank_host_rdata[63:32];
endmodule

`default_nettype wire
