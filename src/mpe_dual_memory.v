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

    genvar index;
    generate
        for (index = 0; index < 2; index = index + 1) begin : banks
            mpe_core_memory bank (
                .clk(clk),
                .rst_n(rst_n),
                .core_running(core_running[index]),
                .core_req(core_req[index]),
                .core_write(core_write[index]),
                .core_data_space(core_data_space[index]),
                .core_addr(core_addr[index*16 +: 16]),
                .core_wdata(core_wdata[index*32 +: 32]),
                .core_ack(core_ack[index]),
                .core_error(core_error[index]),
                .core_rdata(core_rdata[index*32 +: 32]),
                .host_req(host_req && !host_core[1] && (host_core[0] == (index == 1))),
                .host_write(host_write),
                .host_data_space(host_data_space),
                .host_addr(host_addr),
                .host_wdata(host_wdata),
                .host_ack(bank_host_ack[index]),
                .host_error(bank_host_error[index]),
                .host_rdata(bank_host_rdata[index*32 +: 32])
            );
        end
    endgenerate

    assign host_ack = |bank_host_ack;
    assign host_error = invalid_host_core || (|bank_host_error);
    // Each bank drives zero except during its own accepted host read. Only one
    // bank can receive a host request per edge, so no live selector is needed
    // on the response path when the host presents its next request.
    assign host_rdata = bank_host_rdata[31:0] | bank_host_rdata[63:32];
endmodule

`default_nettype wire
