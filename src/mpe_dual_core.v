// SPDX-License-Identifier: Apache-2.0
// Two programmable engines with private SRAM and a synchronous bring-up port.
`timescale 1ns/1ps
`default_nettype none

module mpe_dual_core (
    input wire clk,
    input wire rst_n,
    input wire [7:0] pins_in,
    input wire [31:0] timestamp,
    input wire control_req,
    input wire [2:0] control_op,
    input wire [1:0] control_core,
    input wire [31:0] control_value,
    output wire control_ack,
    output wire control_error,
    input wire host_req,
    input wire [1:0] host_core,
    input wire host_write,
    input wire host_data_space,
    input wire [15:0] host_addr,
    input wire [31:0] host_wdata,
    output wire host_ack,
    output wire host_error,
    output wire [31:0] host_rdata,
    output wire [7:0] pins_out,
    output wire [7:0] pins_oe,
    output wire [1:0] running,
    output wire [1:0] program_valid,
    output wire [1:0] upload_active,
    output wire [17:0] loaded_words,
    output wire [5:0] phase,
    output wire [33:0] pc,
    output wire [255:0] registers,
    output wire [15:0] out_latch,
    output wire [15:0] output_enable,
    output wire [15:0] owner_mask,
    output wire [15:0] open_drain_mask,
    output wire [3:0] wait_result,
    output wire [1:0] snapshot_valid,
    output wire [7:0] snapshot_cause,
    output wire [33:0] snapshot_pc,
    output wire [63:0] snapshot_timestamp,
    output wire [15:0] snapshot_pins
);
    wire [1:0] engine_control_ack, engine_control_error;
    wire [1:0] mem_req, mem_write, mem_data_space, mem_ack, mem_error;
    wire [31:0] mem_addr;
    wire [63:0] mem_wdata, mem_rdata;
    wire memory_host_ack, memory_host_error;
    reg rejected_control;
    reg rejected_host;

    wire both_command = control_op==3'd6;
    wire both_legal = control_core==2'd3 && running==0 && program_valid==2'b11 &&
        {1'b0,control_value[15:0]}<{8'd0,loaded_words[8:0]} &&
        {1'b0,control_value[31:16]}<{8'd0,loaded_words[17:9]};
    wire route_control = control_req && !host_req &&
        (both_command ? both_legal : !control_core[1]);
    wire selected_upload = host_core==0 ? upload_active[0] :
                           host_core==1 ? upload_active[1] : 1'b0;
    wire illegal_program_write = host_write && !host_data_space &&
                                 !host_core[1] && !selected_upload;
    wire route_host = host_req && !control_req && !illegal_program_write;

    always @(posedge clk or negedge rst_n) begin
        if (!rst_n) begin
            rejected_control <= 0;
            rejected_host <= 0;
        end else begin
            rejected_control <= control_req && !route_control;
            rejected_host <= host_req && !route_host;
        end
    end

    genvar index;
    generate
        for (index=0; index<2; index=index+1) begin : cores
            wire selected = both_command || (control_core[0]==(index==1));
            wire [31:0] engine_control_value = both_command ?
                {16'd0,control_value[index*16 +: 16]} : control_value;
            mpe_core engine (
                .clk(clk), .rst_n(rst_n), .pins_in(pins_in), .timestamp(timestamp),
                .peer_owner_mask(owner_mask[(1-index)*8 +: 8]),
                .control_req(route_control && selected),
                .control_op(both_command ? 3'd3 : control_op),
                .control_value(engine_control_value),
                .control_ack(engine_control_ack[index]), .control_error(engine_control_error[index]),
                .running(running[index]), .program_valid(program_valid[index]),
                .upload_active(upload_active[index]), .loaded_words(loaded_words[index*9 +: 9]),
                .phase(phase[index*3 +: 3]), .pc(pc[index*17 +: 17]),
                .registers(registers[index*128 +: 128]),
                .out_latch(out_latch[index*8 +: 8]), .output_enable(output_enable[index*8 +: 8]),
                .owner_mask(owner_mask[index*8 +: 8]), .open_drain_mask(open_drain_mask[index*8 +: 8]),
                .wait_result(wait_result[index*2 +: 2]), .snapshot_valid(snapshot_valid[index]),
                .snapshot_cause(snapshot_cause[index*4 +: 4]), .snapshot_pc(snapshot_pc[index*17 +: 17]),
                .snapshot_timestamp(snapshot_timestamp[index*32 +: 32]),
                .snapshot_pins(snapshot_pins[index*8 +: 8]),
                .mem_req(mem_req[index]), .mem_write(mem_write[index]),
                .mem_data_space(mem_data_space[index]), .mem_addr(mem_addr[index*16 +: 16]),
                .mem_wdata(mem_wdata[index*32 +: 32]), .mem_ack(mem_ack[index]),
                .mem_error(mem_error[index]), .mem_rdata(mem_rdata[index*32 +: 32])
            );
        end
    endgenerate

    mpe_dual_memory memory (
        .clk(clk), .rst_n(rst_n), .core_running(running), .core_req(mem_req),
        .core_write(mem_write), .core_data_space(mem_data_space), .core_addr(mem_addr),
        .core_wdata(mem_wdata), .core_ack(mem_ack), .core_error(mem_error), .core_rdata(mem_rdata),
        .host_req(route_host), .host_core(host_core), .host_write(host_write),
        .host_data_space(host_data_space), .host_addr(host_addr), .host_wdata(host_wdata),
        .host_ack(memory_host_ack), .host_error(memory_host_error), .host_rdata(host_rdata)
    );
    assign control_ack = |engine_control_ack;
    assign control_error = rejected_control || (|engine_control_error);
    assign host_ack = memory_host_ack;
    assign host_error = rejected_host || memory_host_error;
    assign pins_oe = output_enable[7:0] | output_enable[15:8];
    assign pins_out = (out_latch[7:0]&output_enable[7:0]) |
                      (out_latch[15:8]&output_enable[15:8]);
endmodule

`default_nettype wire
