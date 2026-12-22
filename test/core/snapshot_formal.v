// SPDX-License-Identifier: Apache-2.0
// One production core. Observe the record through its public ports only.
`default_nettype none
module snapshot_formal (
    input wire clk, rst_n,
    input wire [7:0] pins_in, peer_owner_mask,
    input wire [31:0] timestamp, control_value, mem_rdata,
    input wire [3:0] counts,
    input wire [15:0] rx_data,
    input wire [2:0] control_op,
    input wire control_req, mem_ack, mem_error,
    output wire replaced
);
    wire running, valid;
    wire [2:0] phase;
    wire [3:0] cause, saved_counts;
    wire [16:0] pc, saved_pc;
    wire [31:0] saved_time;
    wire [7:0] saved_pins;
    mpe_core core (
        .clk(clk), .rst_n(rst_n), .pins_in(pins_in), .timestamp(timestamp),
        .peer_owner_mask(peer_owner_mask), .mailbox_counts(counts),
        .tx_ready(counts[1:0] < 2), .rx_valid(counts[3:2] != 0), .rx_data(rx_data),
        .control_req(control_req), .control_op(control_op), .control_value(control_value),
        .mem_ack(mem_ack), .mem_error(mem_error), .mem_rdata(mem_rdata),
        .running(running), .phase(phase), .pc(pc), .snapshot_valid(valid),
        .snapshot_cause(cause), .snapshot_pc(saved_pc), .snapshot_timestamp(saved_time),
        .snapshot_pins(saved_pins), .snapshot_mailbox_counts(saved_counts)
    );

    wire host_ack = control_req && control_op == 5 && control_value == 0;
    wire stop = control_req && control_op == 4 && control_value == 0;
    wire firmware_ack = running && phase == 2 && !stop && mem_ack && !mem_error &&
                        mem_rdata == 32'h1a000000;
    wire [60:0] saved = {saved_pc, saved_time, saved_pins, saved_counts};
    reg previous_active, previous_valid, previous_host_ack, previous_firmware_ack;
    reg [64:0] previous_record;
    reg [60:0] previous_inputs;
    always @(posedge clk) begin
        previous_active <= rst_n;
        previous_valid <= valid;
        previous_host_ack <= host_ack;
        previous_firmware_ack <= firmware_ack;
        previous_record <= {cause, saved};
        previous_inputs <= {pc, timestamp, pins_in, counts};
    end

    always @* begin
        if (!valid) assert({cause, saved} == 0);
        if (rst_n && previous_active) begin
            if (previous_firmware_ack)
                assert(!valid);
            else if (previous_valid && !previous_host_ack)
                assert(valid && {cause, saved} == previous_record);
            else if (valid)
                assert(saved == previous_inputs);
        end
    end
    // A full transmit FIFO followed by an empty receive FIFO on an ACK edge.
    assign replaced = rst_n && previous_active && previous_valid && previous_host_ack &&
                      valid && previous_record[64:61] == 8 && cause == 9 &&
                      previous_record[3:0] == 4'b0010 && saved_counts == 4'b0001;
endmodule
`default_nettype wire
