// SPDX-License-Identifier: Apache-2.0
// One physical SRAM port shared by one core and the stopped-core host loader.
// Requests are already synchronous to clk; this is not a CDC or SPI interface.
`timescale 1ns/1ps
`default_nettype none

module mpe_core_memory (
    input  wire        clk,
    input  wire        rst_n,
    input  wire        core_running,

    input  wire        core_req,
    input  wire        core_write,
    input  wire        core_data_space,
    input  wire [15:0] core_addr,
    input  wire [31:0] core_wdata,
    output reg         core_ack,
    output reg         core_error,
    output wire [31:0] core_rdata,

    input  wire        host_req,
    input  wire        host_write,
    input  wire        host_data_space,
    input  wire [15:0] host_addr,
    input  wire [31:0] host_wdata,
    output reg         host_ack,
    output reg         host_error,
    output wire [31:0] host_rdata
);
    // Range checks precede narrowing. Program and data each have 256 words.
    // An executing core can fetch instructions and read/write data, but it
    // cannot modify its instruction image. Host writes require a stopped core.
    wire core_accept = core_req && core_running &&
                       (core_addr[15:8] == 8'h00) &&
                       (!core_write || core_data_space);
    wire host_accept = host_req && !core_running &&
                       (host_addr[15:8] == 8'h00);
    wire selected_write = core_running ? core_write : host_write;
    wire selected_data_space = core_running ? core_data_space : host_data_space; /* verilator lint_off UNUSEDSIGNAL */
    wire [15:0] selected_addr = core_running ? core_addr : host_addr;             /* verilator lint_on UNUSEDSIGNAL */
    wire [31:0] selected_wdata = core_running ? core_wdata : host_wdata;

    wire mem_enable = rst_n && (core_accept || host_accept);
    wire [8:0] mem_addr = {selected_data_space, selected_addr[7:0]};
    wire [31:0] mem_wmask = selected_data_space ? 32'h0000ffff : 32'hffffffff;
    wire [31:0] mem_rdata;
    reg core_read_valid;
    reg host_read_valid;
    reg response_data_space;

    // SRAM and response flags sample the same edge. Its registered output is
    // consumed during the following cycle; another data register would add an
    // unwanted cycle to the current FETCH/EXEC/LOAD contract.
    always @(posedge clk or negedge rst_n) begin
        if (!rst_n) begin
            core_ack <= 1'b0;
            core_error <= 1'b0;
            host_ack <= 1'b0;
            host_error <= 1'b0;
            core_read_valid <= 1'b0;
            host_read_valid <= 1'b0;
            response_data_space <= 1'b0;
        end else begin
            core_ack <= core_accept;
            core_error <= core_req && !core_accept;
            host_ack <= host_accept;
            host_error <= host_req && !host_accept;
            core_read_valid <= core_accept && !core_write;
            host_read_valid <= host_accept && !host_write;
            if ((core_accept || host_accept) && !selected_write)
                response_data_space <= selected_data_space;
        end
    end

    wire [31:0] read_value = response_data_space ? {16'h0000, mem_rdata[15:0]} : mem_rdata;
    assign core_rdata = core_read_valid ? read_value : 32'h00000000;
    assign host_rdata = host_read_valid ? read_value : 32'h00000000;

    // The real macro is retained for synthesis; simulation supplies the pinned
    // IHP wrapper plus its FUNCTIONAL model. No inferred RAM replacement here.
    RM_IHPSG13_1P_512x32_c2_bm_bist sram (
        .A_CLK(clk),
        .A_MEN(mem_enable),
        .A_WEN(mem_enable && selected_write),
        .A_REN(mem_enable && !selected_write),
        .A_ADDR(mem_addr),
        .A_DIN(selected_wdata),
        .A_DLY(1'b1),
        .A_DOUT(mem_rdata),
        .A_BM(mem_wmask),
        .A_BIST_CLK(1'b0),
        .A_BIST_EN(1'b0),
        .A_BIST_MEN(1'b0),
        .A_BIST_WEN(1'b0),
        .A_BIST_REN(1'b0),
        .A_BIST_ADDR(9'h000),
        .A_BIST_DIN(32'h00000000),
        .A_BIST_BM(32'h00000000)
    );
endmodule

`default_nettype wire
