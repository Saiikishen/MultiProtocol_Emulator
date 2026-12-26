// SPDX-License-Identifier: Apache-2.0
// Observe synchronized GPIO samples. Hold the validated configuration stable
// while armed. Each hit describes the sample just taken, with no sticky state.
`timescale 1ns/1ps
`default_nettype none

module mpe_timing_rules (
    input wire clk,
    input wire rst_n,
    input wire armed,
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
    output reg [2:0] hits,
    output reg [16:0] width_interval,
    output reg [16:0] window_interval,
    // Same decisions before the output registers, for synchronous capture
    // alongside the timestamp, pins and execution state on this edge.
    output wire [2:0] decision_hits,
    output wire [16:0] decision_width,
    output wire [16:0] decision_window
);
    // Zero is idle. On the sample after an opening edge the age is one.
    // Keep 65536 distinct from the largest legal upper bound of 65535.
    function [16:0] advance;
        input [16:0] age;
        begin
            advance = age[16] ? 17'd65536 : age + 17'd1;
        end
    endfunction

    reg sampled, prev_a, prev_b;
    reg [16:0] width_age, window_age;
    reg [15:0] remaining;
    wire a = pins[pin_a];
    wire b = pins[pin_b];
    wire enter = sampled && a!=prev_a && a==start_level;
    wire leave_a = sampled && a!=prev_a && a!=start_level;
    wire response = sampled && b!=prev_b && b==response_level;

    // I2C uses A=SCL, B=SDA and falling SCL as the opening edge. Only
    // changes sampled with SCL low qualify for the data timing rule.
    wire cancel_window = i2c && a;
    wire expected_edge = i2c ? leave_a : response;
    wire width_bad = width_age<{1'b0, width_min} || width_age>{1'b0, width_max};
    wire window_bad = window_age<{1'b0, window_min} || window_age>{1'b0, window_max};
    wire width_hit = enable[0] && width_age!=0 && leave_a && width_bad;
    wire window_hit = enable[1] && (window_age!=0 || enter) &&
                      !cancel_window && response && window_bad;
    wire missing_hit = enable[2] && !expected_edge &&
                       (remaining==1 || (remaining==0 && enter && deadline==0));

    assign decision_hits = armed ? {missing_hit, window_hit, width_hit} : 3'b000;
    assign decision_width = decision_hits[0] ? width_age : 17'd0;
    assign decision_window = decision_hits[1] ? window_age : 17'd0;

    always @(posedge clk or negedge rst_n) begin
        if (!rst_n) begin
            sampled <= 1'b0;
            prev_a <= 1'b0;
            prev_b <= 1'b0;
            width_age <= 0;
            window_age <= 0;
            remaining <= 0;
            hits <= 0;
            width_interval <= 0;
            window_interval <= 0;
        end else begin
            // The first armed tick establishes the baseline. A pulse
            // already in progress at that point has no known opening time.
            sampled <= armed;
            prev_a <= a;
            prev_b <= b;
            hits <= decision_hits;
            width_interval <= decision_width;
            window_interval <= decision_window;

            if (!armed || !enable[0] || leave_a)
                width_age <= 0;
            else if (enter || width_age!=0)
                width_age <= advance(width_age);

            // A response consumes the oldest opening, including when A
            // retriggers on this edge. A new pair can also finish at age 0.
            if (!armed || !enable[1] || cancel_window || response)
                window_age <= 0;
            else if (enter || window_age!=0)
                window_age <= advance(window_age);

            // An event on the deadline wins. Expiry leaves the independent
            // interval measurement free to observe a later response.
            if (!armed || !enable[2] || expected_edge)
                remaining <= 0;
            else if (remaining!=0)
                remaining <= remaining - 16'd1;
            else if (enter)
                remaining <= deadline;
        end
    end
endmodule

`default_nettype wire
