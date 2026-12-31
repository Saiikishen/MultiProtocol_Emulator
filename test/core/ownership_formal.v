// SPDX-License-Identifier: Apache-2.0
// Both production cores, their shared control decoder and the GPIO combiner.
// The script replaces only the two SRAM macro outputs with arbitrary words.
`default_nettype none
module ownership_formal (
    input wire clk, rst_n, control_req, host_req, host_write, host_data_space,
    input wire [1:0] control_core, host_core,
    input wire [2:0] control_op,
    input wire [7:0] pins_in,
    input wire [15:0] host_addr,
    input wire [31:0] timestamp, control_value, host_wdata,
    output wire contested
);
    wire control_ack, control_error;
    wire [1:0] running;
    wire [15:0] owners, drains, enables, latches;
    wire [7:0] pins_out, pins_oe;
    mpe_dual_core dut (
        .clk(clk), .rst_n(rst_n), .pins_in(pins_in), .timestamp(timestamp),
        .control_req(control_req), .control_op(control_op),
        .control_core(control_core), .control_value(control_value),
        .control_ack(control_ack), .control_error(control_error),
        .host_req(host_req), .host_core(host_core), .host_write(host_write),
        .host_data_space(host_data_space), .host_addr(host_addr), .host_wdata(host_wdata),
        .running(running), .owner_mask(owners), .open_drain_mask(drains),
        .output_enable(enables), .out_latch(latches),
        .pins_out(pins_out), .pins_oe(pins_oe)
    );

    // Predict the only permitted changes to either mask. In particular a
    // rejected request must leave the selected core AND its peer untouched.
    wire configure = control_req && control_op == 2;
    wire target = control_core[0];
    wire [7:0] owner = control_value[7:0];
    wire [7:0] drain = control_value[15:8];
    wire [7:0] peer = target ? owners[7:0] : owners[15:8];
    wire eligible = configure && !host_req && !control_core[1] &&
                    !running[target] && !control_value[31:16] && !(drain & ~owner);
    wire conflict = |(peer & owner);
    wire accept = eligible && !conflict;
    wire stop = control_req && !host_req && control_op == 4 &&
                !control_core[1] && control_value == 0;
    reg active, checked, accepted;
    reg [15:0] expected_owners, expected_drains;
    reg [1:0] stopped;
    reg saw_conflict;
    always @(posedge clk) begin
        active <= rst_n;
        checked <= configure;
        accepted <= accept;
        expected_owners <= !accept ? owners :
                          target ? {owner, owners[7:0]} : {owners[15:8], owner};
        expected_drains <= !accept ? drains :
                          target ? {drain, drains[7:0]} : {drains[15:8], drain};
        stopped <= stop ? (target ? 2'b10 : 2'b01) : 2'b00;
        saw_conflict <= rst_n && (saw_conflict || (eligible && conflict));
    end

    always @* begin
        assert(!(owners[7:0] & owners[15:8]));
        assert(!(drains & ~owners));
        assert(!(enables & ~owners));
        assert(!(enables[7:0] & enables[15:8]));
        assert(!(enables & drains & latches));
        assert(running[0] || !enables[7:0]);
        assert(running[1] || !enables[15:8]);
        assert(pins_oe == ((owners[7:0] & enables[7:0]) |
                           (owners[15:8] & enables[15:8])));
        assert(pins_out == (pins_oe & (owners[7:0] & latches[7:0] |
                                      owners[15:8] & latches[15:8])));
        if (!rst_n) assert({owners, drains, pins_oe, pins_out} == 0);
        if (rst_n && active) begin
            assert(owners == expected_owners && drains == expected_drains);
            if (checked) assert({control_ack, control_error} == {accepted, !accepted});
            assert(!(running & stopped));
        end
    end

    // First reject an otherwise legal overlapping request. Then exercise
    // both drivers at once, one open-drain low and one push-pull high.
    assign contested = rst_n && saw_conflict && |(drains[7:0] & enables[7:0]) &&
                       |(enables[15:8] & latches[15:8]);
endmodule
`default_nettype wire
