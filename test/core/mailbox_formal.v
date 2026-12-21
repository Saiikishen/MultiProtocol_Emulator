// SPDX-License-Identifier: Apache-2.0
// Independent two-slot ring scoreboard for the synthesizable shift FIFO.
`default_nettype none
module mailbox_formal (
    input wire clk, rst_n, clear, push, pop,
    input wire [15:0] data,
    output wire exercised
);
    wire [1:0] count;
    wire [15:0] head;
    mpe_mailbox dut (
        .clk(clk), .rst_n(rst_n), .clear(clear), .push(push), .pop(pop),
        .data(data), .count(count), .head(head)
    );

    // The high bit tracks wraps. Matching positions are empty when wrap
    // bits match, full when the write pointer is a lap ahead.
    reg [1:0] wr, rd;
    reg [15:0] even, odd;
    wire empty = wr==rd;
    wire full = wr=={~rd[1],rd[0]};
    reg saw_empty_pair, saw_middle_pair, saw_full_pair;
    always @(posedge clk or negedge rst_n) begin
        if (!rst_n) begin
            wr <= 0;
            rd <= 0;
            saw_empty_pair <= 0;
            saw_middle_pair <= 0;
            saw_full_pair <= 0;
        end else if (clear) begin
            wr <= 0;
            rd <= 0;
        end else begin
            if (push && !full) wr <= wr+2'd1;
            if (pop && !empty) rd <= rd+2'd1;
            if (push && pop) begin
                if (empty) saw_empty_pair <= 1;
                else if (full) saw_full_pair <= 1;
                else saw_middle_pair <= 1;
            end
        end
    end
    always @(posedge clk) begin
        if (rst_n && !clear && push && !full) begin
            if (wr[0]) odd <= data;
            else even <= data;
        end
    end

    always @* begin
        assert(count<=2);
        assert(count==(wr-rd));
        if (!empty) assert(head==(rd[0] ? odd : even));
    end
    assign exercised = saw_empty_pair && saw_middle_pair && saw_full_pair;
endmodule
`default_nettype wire
