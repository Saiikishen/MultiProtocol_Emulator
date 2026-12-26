// SPDX-License-Identifier: Apache-2.0
// First violation on the synchronized sample bus. The caller presents the
// current decisions, not the preceding cycle's registered detector outputs.
`timescale 1ns/1ps
`default_nettype none

module mpe_monitor_record (
    input wire clk,
    input wire rst_n,
    input wire ack,
    input wire [2:0] hits,
    input wire [16:0] width_interval,
    input wire [16:0] window_interval,
    input wire [15:0] deadline,
    input wire [31:0] timestamp,
    input wire [7:0] pins,
    input wire [33:0] pc,
    input wire [5:0] phase,
    input wire [1:0] running,
    input wire [3:0] mailbox_counts,
    output reg record_valid,
    output reg [1:0] record_rule,
    output reg [2:0] record_hits,
    output reg [16:0] record_interval,
    output reg [31:0] record_timestamp,
    output reg [7:0] record_pins,
    output reg [33:0] record_pc,
    output reg [5:0] record_phase,
    output reg [1:0] record_running,
    output reg [3:0] record_mailbox_counts
);
    localparam [1:0] WIDTH = 2'd1, WINDOW = 2'd2, MISSING = 2'd3;

    task clear_record;
        begin
            record_valid <= 0;
            record_rule <= 0;
            record_hits <= 0;
            record_interval <= 0;
            record_timestamp <= 0;
            record_pins <= 0;
            record_pc <= 0;
            record_phase <= 0;
            record_running <= 0;
            record_mailbox_counts <= 0;
        end
    endtask

    always @(posedge clk or negedge rst_n) begin
        if (!rst_n)
            clear_record;
        else if ((|hits) && (!record_valid || ack)) begin
            // ACK frees the slot in time for a hit on this very sample.
            // Retain simultaneous causes, with one interval in ID order.
            record_valid <= 1'b1;
            record_hits <= hits;
            record_rule <= hits[0] ? WIDTH : hits[1] ? WINDOW : MISSING;
            record_interval <= hits[0] ? width_interval :
                               hits[1] ? window_interval : {1'b0, deadline};
            record_timestamp <= timestamp;
            record_pins <= pins;
            record_pc <= pc;
            record_phase <= phase;
            record_running <= running;
            record_mailbox_counts <= mailbox_counts;
        end else if (ack)
            clear_record;
    end
endmodule
`default_nettype wire
