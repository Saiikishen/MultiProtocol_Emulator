// SPDX-License-Identifier: Apache-2.0
// Check the record interface independently of how the timing rules generate hits.
`default_nettype none
module monitor_record_formal (
    input wire clk, rst_n, ack,
    input wire [2:0] hits,
    input wire [16:0] width_interval, window_interval,
    input wire [15:0] deadline,
    input wire [31:0] timestamp,
    input wire [7:0] pins,
    input wire [33:0] pc,
    input wire [5:0] phase,
    input wire [1:0] running,
    input wire [3:0] mailbox_counts,
    output wire replaced
);
    wire valid;
    wire [1:0] rule, saved_running;
    wire [2:0] saved_hits;
    wire [16:0] interval;
    wire [31:0] saved_time;
    wire [7:0] saved_pins;
    wire [33:0] saved_pc;
    wire [5:0] saved_phase;
    wire [3:0] saved_counts;
    mpe_monitor_record dut (
        .clk(clk), .rst_n(rst_n), .ack(ack), .hits(hits),
        .width_interval(width_interval), .window_interval(window_interval),
        .deadline(deadline), .timestamp(timestamp), .pins(pins),
        .pc(pc), .phase(phase), .running(running), .mailbox_counts(mailbox_counts),
        .record_valid(valid), .record_rule(rule), .record_hits(saved_hits),
        .record_interval(interval), .record_timestamp(saved_time), .record_pins(saved_pins),
        .record_pc(saved_pc), .record_phase(saved_phase), .record_running(saved_running),
        .record_mailbox_counts(saved_counts)
    );

    wire [85:0] saved = {saved_time, saved_pins, saved_pc, saved_phase, saved_running, saved_counts};
    wire [107:0] record = {rule, saved_hits, interval, saved};
    reg previous_active, previous_valid, previous_ack, replacing_collision;
    reg [107:0] previous_record;
    reg [85:0] previous_inputs;
    reg [2:0] previous_hits;
    reg [16:0] previous_width, previous_window;
    reg [15:0] previous_deadline;
    always @(posedge clk) begin
        previous_active <= rst_n;
        previous_valid <= valid;
        previous_ack <= ack;
        previous_record <= record;
        previous_inputs <= {timestamp, pins, pc, phase, running, mailbox_counts};
        previous_hits <= hits;
        previous_width <= width_interval;
        previous_window <= window_interval;
        previous_deadline <= deadline;
        replacing_collision <= rst_n && valid && ack && saved_hits == 3'b011 &&
                               rule == 1 && saved_time == 32'hffffffff &&
                               hits == 3'b100 && timestamp == 0;
    end

    always @* begin
        if (!valid) assert(record == 0);
        if (!rst_n || !previous_active)
            assert(!valid);
        else if (previous_valid && !previous_ack)
            assert(valid && record == previous_record);
        else if (previous_hits == 0)
            assert(!valid);
        else begin
            // A new hit wins over ACK, including when the slot was full.
            assert(valid && saved_hits == previous_hits && saved == previous_inputs);
            if (previous_hits[0])
                assert(rule == 1 && interval == previous_width);
            else if (previous_hits[1])
                assert(rule == 2 && interval == previous_window);
            else
                assert(rule == 3 && interval == {1'b0, previous_deadline});
        end
    end
    assign replaced = rst_n && replacing_collision && valid && saved_hits == 3'b100 &&
                      rule == 3 && saved_time == 0;
endmodule
`default_nettype wire
