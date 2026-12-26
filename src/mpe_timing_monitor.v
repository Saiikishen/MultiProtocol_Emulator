// SPDX-License-Identifier: Apache-2.0
// Passive observer. The rule outputs and retained record sample in parallel.
`timescale 1ns/1ps
`default_nettype none

module mpe_timing_monitor (
    input wire clk,
    input wire rst_n,
    input wire armed,
    input wire ack,
    input wire [7:0] pins,
    input wire [2:0] pin_a,
    input wire [2:0] pin_b,
    input wire start_level,
    input wire response_level,
    input wire i2c,
    input wire [2:0] enable,
    input wire [15:0] width_min,
    input wire [15:0] width_max,
    input wire [15:0] window_min,
    input wire [15:0] window_max,
    input wire [15:0] deadline,
    input wire [31:0] timestamp,
    input wire [33:0] pc,
    input wire [5:0] phase,
    input wire [1:0] running,
    input wire [3:0] mailbox_counts,
    output wire [2:0] hits,
    output wire [16:0] width_interval,
    output wire [16:0] window_interval,
    output wire record_valid,
    output wire [1:0] record_rule,
    output wire [2:0] record_hits,
    output wire [16:0] record_interval,
    output wire [31:0] record_timestamp,
    output wire [7:0] record_pins,
    output wire [33:0] record_pc,
    output wire [5:0] record_phase,
    output wire [1:0] record_running,
    output wire [3:0] record_mailbox_counts
);
    wire [2:0] decision_hits;
    wire [16:0] decision_width, decision_window;

    mpe_timing_rules rules (
        .clk(clk), .rst_n(rst_n), .armed(armed), .pins(pins),
        .pin_a(pin_a), .pin_b(pin_b), .start_level(start_level),
        .response_level(response_level), .i2c(i2c), .enable(enable),
        .width_min(width_min), .width_max(width_max),
        .window_min(window_min), .window_max(window_max), .deadline(deadline),
        .hits(hits), .width_interval(width_interval), .window_interval(window_interval),
        .decision_hits(decision_hits), .decision_width(decision_width),
        .decision_window(decision_window)
    );

    mpe_monitor_record first_violation (
        .clk(clk), .rst_n(rst_n), .ack(ack), .hits(decision_hits),
        .width_interval(decision_width), .window_interval(decision_window),
        .deadline(deadline), .timestamp(timestamp), .pins(pins),
        .pc(pc), .phase(phase), .running(running), .mailbox_counts(mailbox_counts),
        .record_valid(record_valid), .record_rule(record_rule), .record_hits(record_hits),
        .record_interval(record_interval), .record_timestamp(record_timestamp),
        .record_pins(record_pins), .record_pc(record_pc), .record_phase(record_phase),
        .record_running(record_running), .record_mailbox_counts(record_mailbox_counts)
    );
endmodule
`default_nettype wire
