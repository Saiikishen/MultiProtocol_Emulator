// SPDX-License-Identifier: Apache-2.0
// Three independent records on the same synchronous samples. Use actual
// processor execution and SRAM reads, with the direct (pre-SPI) control port.
`timescale 1ns/1ps
`default_nettype none
module tb_monitor_cores;
    reg clk = 0, rst_n = 1, armed = 0, ack = 0;
    reg [7:0] pins = 1;
    reg [31:0] timestamp = 0;
    reg [15:0] deadline = 2;
    reg control_req = 0, host_req = 0;
    reg [2:0] control_op = 0;
    reg [1:0] control_core = 0, host_core = 0;
    reg [31:0] control_value = 0, host_wdata = 0;
    reg [15:0] host_addr = 0;
    wire control_ack, control_error, host_ack, host_error;
    wire [1:0] running, snapshot_valid;
    wire [5:0] phase;
    wire [33:0] pc, snapshot_pc;
    wire [3:0] mailbox_counts;
    wire [7:0] snapshot_cause, snapshot_mailbox_counts;
    wire [63:0] snapshot_timestamp;
    wire [15:0] snapshot_pins;

    mpe_dual_core engines (
        .clk(clk), .rst_n(rst_n), .pins_in(pins), .timestamp(timestamp),
        .control_req(control_req), .control_op(control_op), .control_core(control_core),
        .control_value(control_value), .control_ack(control_ack), .control_error(control_error),
        .host_req(host_req), .host_core(host_core), .host_addr(host_addr),
        .host_write(1'b1), .host_data_space(1'b0), .host_wdata(host_wdata),
        .host_ack(host_ack), .host_error(host_error), .running(running), .pc(pc),
        .phase(phase), .mailbox_counts(mailbox_counts), .snapshot_valid(snapshot_valid),
        .snapshot_cause(snapshot_cause), .snapshot_pc(snapshot_pc),
        .snapshot_timestamp(snapshot_timestamp), .snapshot_pins(snapshot_pins),
        .snapshot_mailbox_counts(snapshot_mailbox_counts)
    );

    wire [2:0] hits, record_hits;
    wire record_valid;
    wire [1:0] record_rule, record_running;
    wire [16:0] record_interval;
    wire [31:0] record_timestamp;
    wire [7:0] record_pins;
    wire [33:0] record_pc;
    wire [5:0] record_phase;
    wire [3:0] record_mailbox_counts;
    mpe_timing_monitor monitor (
        .clk(clk), .rst_n(rst_n), .armed(armed), .ack(ack), .pins(pins),
        .timestamp(timestamp), .pc(pc), .phase(phase), .running(running),
        .mailbox_counts(mailbox_counts), .pin_a(3'd0), .pin_b(3'd1),
        .start_level(1'b0), .response_level(1'b1), .i2c(1'b0), .enable(3'b111),
        .width_min(16'd3), .width_max(16'd3), .window_min(16'd1), .window_max(16'd1),
        .deadline(deadline), .hits(hits), .record_valid(record_valid),
        .record_rule(record_rule), .record_hits(record_hits), .record_interval(record_interval),
        .record_timestamp(record_timestamp), .record_pins(record_pins), .record_pc(record_pc),
        .record_phase(record_phase), .record_running(record_running),
        .record_mailbox_counts(record_mailbox_counts)
    );

    // Expectations change only at the specified captures and acknowledgments.
    // Compare even the invalid fields on every edge, including reset and upload.
    wire [108:0] observed = {record_valid, record_rule, record_hits, record_interval,
        record_timestamp, record_pins, record_pc, record_phase, record_running, record_mailbox_counts};
    reg [108:0] expected = 0;
    reg [65:0] expected_core [0:1];
    task tick;
        input [7:0] sample;
        input monitor_ack;
        input [2:0] expected_hits;
        integer i;
        reg [65:0] actual;
        begin
            pins = sample;
            ack = monitor_ack;
            #5 clk = 1;
            #1;
            if ({control_ack, host_ack, control_error, host_error} !== {control_req, host_req, 2'b00})
                $fatal(1, "MONITOR_CORES_FAIL control/memory response at %h", timestamp);
            for (i = 0; i < 2; i = i + 1) begin
                actual = {snapshot_valid[i], snapshot_cause[4*i +: 4], snapshot_pc[17*i +: 17],
                          snapshot_timestamp[32*i +: 32], snapshot_pins[8*i +: 8],
                          snapshot_mailbox_counts[4*i +: 4]};
                if (actual !== expected_core[i])
                    $fatal(1, "MONITOR_CORES_FAIL at %h core=%d expected=%h actual=%h",
                           timestamp, i, expected_core[i], actual);
            end
            if (hits !== expected_hits || observed !== expected)
                $fatal(1, "MONITOR_CORES_FAIL at %h expected=%b/%h actual=%b/%h",
                       timestamp, expected_hits, expected, hits, observed);
            #4 clk = 0;
            timestamp = timestamp + 1;
        end
    endtask

    task control;
        input [1:0] target;
        input [2:0] op;
        input [31:0] value;
        begin
            control_req = 1;
            control_core = target;
            control_op = op;
            control_value = value;
            tick(1, 0, 0);
            control_req = 0;
        end
    endtask

    task write_program;
        input [1:0] target;
        input [15:0] addr;
        input [31:0] instruction;
        begin
            host_req = 1;
            host_core = target;
            host_addr = addr;
            host_wdata = instruction;
            tick(1, 0, 0);
            host_req = 0;
        end
    endtask

    localparam BEGIN_IMAGE = 0, COMMIT_IMAGE = 1, ACK_RECORD = 5, START_BOTH = 6, CLEAR_FIFOS = 7;
    localparam SEND = 32'h1d000000, RECV = 32'h1e000000, HALT = 32'h01000000;
    initial begin
        expected_core[0] = 0;
        expected_core[1] = 0;
        #1 rst_n = 0;
        tick(1, 0, 0);
        rst_n = 1;
        control(0, BEGIN_IMAGE, 0);
        write_program(0, 0, SEND);
        write_program(0, 1, SEND);
        write_program(0, 2, SEND); // Full, zero timeout
        write_program(0, 3, RECV);
        write_program(0, 4, HALT);
        control(0, COMMIT_IMAGE, 5);
        control(1, BEGIN_IMAGE, 0);
        write_program(1, 0, SEND);
        write_program(1, 1, 32'h16710002); // WAIT pin 7 high, timeout 2
        write_program(1, 2, RECV);
        write_program(1, 3, HALT);
        control(1, COMMIT_IMAGE, 4);

        timestamp = 32'hfffffff9;
        armed = 1;
        control(3, START_BOTH, 0);
        repeat (3) tick(1, 0, 0);
        tick(0, 0, 0); // A falls as core 1 enters its wait
        tick(0, 0, 0);

        // Three captures on the last tick before wrap. WIDTH wins over
        // MISSING. Core 1 is still waiting and core 0 is executing SEND.
        expected_core[0] = {1'b1, 4'd8, 17'd2, 32'hffffffff, 8'h55, 4'h6};
        expected_core[1] = {1'b1, 4'd1, 17'd1, 32'hffffffff, 8'h55, 4'h6};
        expected = {1'b1, 2'd1, 3'b101, 17'd2, 32'hffffffff, 8'h55,
                    17'd1, 17'd2, 3'd4, 3'd2, 2'b11, 4'h6};
        tick(8'h55, 0, 3'b101);
        tick(1, 0, 0);

        // ACK + late response replaces only the monitor record. Both cores
        // pop on this edge, so the saved counts (2,1) must precede (1,0).
        expected = {1'b1, 2'd2, 3'b010, 17'd4, 32'd1, 8'h03,
                    17'd2, 17'd3, 3'd2, 3'd2, 2'b11, 4'h6};
        tick(3, 1, 3'b010);
        if (mailbox_counts !== 4'h1) $fatal(1, "MONITOR_CORES_FAIL simultaneous pop");
        tick(0, 0, 0);
        tick(0, 0, 0);
        if (running !== 0) $fatal(1, "MONITOR_CORES_FAIL expected both HALTs");
        tick(0, 0, 3'b100); // MISSING cannot replace WINDOW without an ACK
        expected = 0;
        tick(1, 1, 0); // ACK alone, both core records still held

        // Capture with both engines stopped. Disarm and clear live queues,
        // then acknowledge all three records separately.
        tick(0, 0, 0);
        tick(0, 0, 0);
        expected = {1'b1, 2'd3, 3'b100, 17'd2, 32'd8, 8'h00,
                    17'd3, 17'd4, 6'd0, 2'b00, 4'h1};
        tick(0, 0, 3'b100);
        armed = 0;
        control(3, CLEAR_FIFOS, 0);
        if (mailbox_counts !== 0) $fatal(1, "MONITOR_CORES_FAIL queue clear");
        deadline = 0;
        expected_core[0] = 0;
        control(0, ACK_RECORD, 0);
        expected_core[1] = 0;
        control(1, ACK_RECORD, 0);
        // Re-arm with a new deadline. The immediate expiry cannot overwrite
        // the two-tick result saved before the configuration and FIFO changes.
        armed = 1;
        tick(1, 0, 0);
        tick(0, 0, 3'b100);
        expected = 0;
        tick(0, 1, 0);
        $display("MONITOR_CORES_PASS");
        $finish(0);
    end
endmodule
`default_nettype wire
