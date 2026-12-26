// SPDX-License-Identifier: Apache-2.0
// Serially programmable dual-core system inside the Tiny Tapeout wrapper.
`timescale 1ns/1ps
`default_nettype none

module mpe_system (
    input wire clk,
    input wire rst_n,
    input wire ena,
    input wire host_cs_n,
    input wire host_sck,
    input wire host_mosi,
    input wire [7:0] pins_in,
    output wire host_miso,
    output wire host_ready,
    output wire [7:0] pins_out,
    output wire [7:0] pins_oe
);
    // Disable is destructive: re-enabling requires configuration and reload.
    // Assert asynchronously. Stage 0 feeds only stage 1, whose Q releases reset after two edges.
    wire async_reset_n = rst_n && ena;                  /* verilator lint_off SYNCASYNCNET */
    (* async_reg = "true" *) reg [1:0] reset_release;   /* verilator lint_on SYNCASYNCNET */
    always @(posedge clk or negedge async_reset_n) begin
        if (!async_reset_n) reset_release <= 2'b00;
        else reset_release <= {reset_release[0], 1'b1};
    end
    wire system_rst_n = reset_release[1];

    (* async_reg = "true" *) reg [7:0] pin_meta, pin_sync;
    reg [31:0] timestamp;
    always @(posedge clk or negedge system_rst_n) begin
        if (!system_rst_n) begin
            pin_meta <= 0;
            pin_sync <= 0;
            timestamp <= 0;
        end else begin
            pin_meta <= pins_in;
            pin_sync <= pin_meta;
            timestamp <= timestamp + 32'd1;
        end
    end

    wire request_valid, request_bad, request_busy;
    wire [343:0] request_bytes;
    wire [5:0] request_length;
    wire response_valid, response_take;
    wire [311:0] response_bytes;
    wire serial_miso;
    mpe_spi_link link (
        .clk(clk), .rst_n(system_rst_n), .spi_cs_n(host_cs_n),
        .spi_sck(host_sck), .spi_mosi(host_mosi), .spi_miso(serial_miso),
        .request_busy(request_busy), .request_valid(request_valid),
        .request_bytes(request_bytes), .request_length(request_length),
        .request_bad(request_bad), .response_valid(response_valid),
        .response_bytes(response_bytes), .response_take(response_take)
    );

    wire control_req, control_ack, control_error;
    wire [2:0] control_op;
    wire [1:0] control_core;
    wire [31:0] control_value;
    wire host_req, host_write, host_data_space, host_ack, host_error;
    wire [1:0] host_core;
    wire [15:0] host_addr;
    wire [31:0] host_wdata, host_rdata;
    wire [1:0] running, program_valid, upload_active, snapshot_valid;
    wire [17:0] loaded_words;
    wire [5:0] phase;
    wire [33:0] pc, snapshot_pc;  /* verilator lint_off UNUSEDSIGNAL */
    wire [255:0] registers;       /* verilator lint_on UNUSEDSIGNAL */ // Host testbench probe.
    wire [15:0] out_latch, output_enable, owner_mask, open_drain_mask;
    wire [3:0] wait_result, mailbox_counts;
    wire [7:0] snapshot_cause, snapshot_mailbox_counts;
    wire [63:0] snapshot_timestamp;
    wire [15:0] snapshot_pins;
    wire [7:0] core_pins_out, core_pins_oe;

    wire [91:0] monitor_config;
    wire monitor_armed, monitor_ack, record_valid;
    wire [1:0] record_rule, record_running;
    wire [2:0] record_hits, monitor_hits;
    wire [16:0] record_interval, monitor_width, monitor_window;
    wire [31:0] record_timestamp;
    wire [7:0] record_pins;
    wire [33:0] record_pc;
    wire [5:0] record_phase;
    wire [3:0] record_mailbox_counts;

    // Both engines and the monitor consume the same second-stage GPIO byte
    // on the same edge. There is no return path into execution or pin drive.
    mpe_timing_monitor monitor_i (
        .clk(clk), .rst_n(system_rst_n), .armed(monitor_armed), .ack(monitor_ack),
        .pins(pin_sync), .timestamp(timestamp), .pc(pc), .phase(phase),
        .running(running), .mailbox_counts(mailbox_counts),
        .pin_a(monitor_config[2:0]), .pin_b(monitor_config[5:3]),
        .start_level(monitor_config[6]), .response_level(monitor_config[7]),
        .enable(monitor_config[10:8]), .i2c(monitor_config[11]),
        .width_min(monitor_config[27:12]), .width_max(monitor_config[43:28]),
        .window_min(monitor_config[59:44]), .window_max(monitor_config[75:60]),
        .deadline(monitor_config[91:76]),
        .hits(monitor_hits), .width_interval(monitor_width), .window_interval(monitor_window),
        .record_valid(record_valid), .record_rule(record_rule), .record_hits(record_hits),
        .record_interval(record_interval), .record_timestamp(record_timestamp),
        .record_pins(record_pins), .record_pc(record_pc), .record_phase(record_phase),
        .record_running(record_running), .record_mailbox_counts(record_mailbox_counts)
    );
    // The serial interface reads only the retained record. The testbench
    // checks the transient decisions even while a record is already full.
    wire _unused_live = &{1'b0, monitor_hits, monitor_width, monitor_window};

    mpe_host_controller controller (
        .clk(clk), .rst_n(system_rst_n), .timestamp(timestamp),
        .request_valid(request_valid), .request_bytes(request_bytes),
        .request_length(request_length), .request_bad(request_bad),
        .request_busy(request_busy), .response_valid(response_valid),
        .response_bytes(response_bytes), .response_take(response_take),
        .control_req(control_req), .control_op(control_op),
        .control_core(control_core), .control_value(control_value),
        .control_ack(control_ack), .control_error(control_error),
        .host_req(host_req), .host_core(host_core), .host_write(host_write),
        .host_data_space(host_data_space), .host_addr(host_addr),
        .host_wdata(host_wdata), .host_ack(host_ack), .host_error(host_error),
        .host_rdata(host_rdata), .running(running), .program_valid(program_valid),
        .upload_active(upload_active), .loaded_words(loaded_words),
        .phase(phase), .pc(pc), .out_latch(out_latch), .output_enable(output_enable),
        .owner_mask(owner_mask), .open_drain_mask(open_drain_mask),
        .wait_result(wait_result), .mailbox_counts(mailbox_counts),
        .snapshot_valid(snapshot_valid),
        .snapshot_cause(snapshot_cause), .snapshot_pc(snapshot_pc),
        .snapshot_timestamp(snapshot_timestamp), .snapshot_pins(snapshot_pins),
        .snapshot_mailbox_counts(snapshot_mailbox_counts),
        .monitor_config(monitor_config), .monitor_armed(monitor_armed), .monitor_ack(monitor_ack),
        .record_valid(record_valid), .record_rule(record_rule), .record_hits(record_hits),
        .record_interval(record_interval), .record_timestamp(record_timestamp),
        .record_pins(record_pins), .record_pc(record_pc), .record_phase(record_phase),
        .record_running(record_running), .record_mailbox_counts(record_mailbox_counts)
    );

    mpe_dual_core engines (
        .clk(clk), .rst_n(system_rst_n), .pins_in(pin_sync), .timestamp(timestamp),
        .control_req(control_req), .control_op(control_op),
        .control_core(control_core), .control_value(control_value),
        .control_ack(control_ack), .control_error(control_error),
        .host_req(host_req), .host_core(host_core), .host_write(host_write),
        .host_data_space(host_data_space), .host_addr(host_addr),
        .host_wdata(host_wdata), .host_ack(host_ack), .host_error(host_error),
        .host_rdata(host_rdata), .pins_out(core_pins_out), .pins_oe(core_pins_oe),
        .running(running), .program_valid(program_valid), .upload_active(upload_active),
        .loaded_words(loaded_words), .phase(phase), .pc(pc), .registers(registers),
        .out_latch(out_latch), .output_enable(output_enable), .owner_mask(owner_mask),
        .open_drain_mask(open_drain_mask), .wait_result(wait_result),
        .mailbox_counts(mailbox_counts),
        .snapshot_valid(snapshot_valid), .snapshot_cause(snapshot_cause),
        .snapshot_pc(snapshot_pc), .snapshot_timestamp(snapshot_timestamp),
        .snapshot_pins(snapshot_pins), .snapshot_mailbox_counts(snapshot_mailbox_counts)
    );

    assign pins_out = async_reset_n && system_rst_n ? core_pins_out : 8'd0;
    assign pins_oe = async_reset_n && system_rst_n ? core_pins_oe : 8'd0;
    assign host_miso = async_reset_n && system_rst_n ? serial_miso : 1'b0;
    assign host_ready = async_reset_n && system_rst_n && response_valid;
endmodule
`default_nettype wire
