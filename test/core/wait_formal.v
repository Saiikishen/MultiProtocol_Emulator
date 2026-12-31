// SPDX-License-Identifier: Apache-2.0
// Check one arbitrary transition, including the entire 16-bit wait count range.
// The Yosys script exposes three state signals as read-only ports on the DUT.
`default_nettype none
module wait_formal (
    input wire clk, rst_n,
    input wire [7:0] pins_in, peer_owner_mask,
    input wire [31:0] timestamp, control_value, mem_rdata,
    input wire [3:0] counts,
    input wire [15:0] rx_data,
    input wire [2:0] control_op,
    input wire control_req, mem_ack, mem_error,
    output wire deadline_recv
);
    localparam STOPPED = 3'd0, FETCH = 3'd1, EXEC = 3'd2, WAITING = 3'd4;
    localparam NONE = 2'd0, EVENT = 2'd1, TIMEOUT = 2'd2;
    wire [2:0] phase, wait_index;
    wire [1:0] wait_kind, wait_result;
    wire [15:0] remaining, tx_data;
    wire [16:0] pc, saved_pc;
    wire [127:0] registers;
    wire [7:0] enable, latch, saved_pins;
    wire [3:0] cause, saved_counts;
    wire [31:0] saved_time;
    wire running, valid, mem_req, tx_push, rx_pop;

    mpe_core core (
        .clk(clk), .rst_n(rst_n), .pins_in(pins_in), .timestamp(timestamp),
        .peer_owner_mask(peer_owner_mask), .mailbox_counts(counts),
        .tx_ready(counts[1:0] < 2), .rx_valid(counts[3:2] != 0), .rx_data(rx_data),
        .control_req(control_req), .control_op(control_op), .control_value(control_value),
        .mem_ack(mem_ack), .mem_error(mem_error), .mem_rdata(mem_rdata), .mem_req(mem_req),
        .running(running), .phase(phase), .pc(pc), .registers(registers),
        .output_enable(enable), .out_latch(latch), .tx_data(tx_data), .tx_push(tx_push),
        .rx_pop(rx_pop), .wait_result(wait_result), .snapshot_valid(valid),
        .snapshot_cause(cause), .snapshot_pc(saved_pc), .snapshot_timestamp(saved_time),
        .snapshot_pins(saved_pins), .snapshot_mailbox_counts(saved_counts),
        .remaining(remaining), .wait_kind(wait_kind), .wait_index(wait_index)
    );

    // Canonical WAIT, SEND and RECV words. A pending wait ignores new SRAM data.
    wire [7:0] op = mem_rdata[31:24];
    wire gpio_wait = op == 8'h16 && mem_rdata[19:17] == 0;
    wire mailbox_wait = (op == 8'h1d || op == 8'h1e) && mem_rdata[19:16] == 0;
    wire issue = phase == EXEC && mem_ack && !mem_error && !mem_rdata[23] &&
                 (gpio_wait || mailbox_wait);
    wire pending = phase == WAITING && remaining != 0 && wait_result == NONE;
    wire check = rst_n && running && (issue || pending);
    wire stop = control_req && control_op == 4 && control_value == 0;
    wire ack = control_req && control_op == 5 && control_value == 0;

    wire [2:0] index = issue ? mem_rdata[22:20] : wait_index;
    wire [1:0] kind = issue ? (gpio_wait ? {1'b0, mem_rdata[16]} :
                               op == 8'h1d ? 2'd2 : 2'd3) : wait_kind;
    wire send_ok = kind == 2 && counts[1:0] < 2;
    wire recv_ok = kind == 3 && counts[3:2] != 0;
    wire ready = send_ok || recv_ok || (kind < 2 && pins_in[index] == kind[0]);
    // Samples still allowed *after* the current edge. A hit wins even at zero.
    wire [15:0] budget = issue ? mem_rdata[15:0] : remaining - 16'd1;
    wire stall = !stop && !ready && budget != 0;
    wire expire = !stop && !ready && budget == 0;
    wire [3:0] reason = kind == 2 ? 4'd8 : kind == 3 ? 4'd9 : 4'd1;
    wire [64:0] record = {cause, saved_pc, saved_time, saved_pins, saved_counts};

    // Register the specification on the sampling edge. Initial DUT state is
    // free in the proof. Only the history flags start at zero.
    reg observe = 0;
    reg tie = 0;
    reg [2:0] next_phase, next_index;
    reg [1:0] next_result, next_kind;
    reg [15:0] next_count;
    reg [16:0] next_pc;
    reg [7:0] next_enable, next_latch;
    reg [127:0] next_registers;
    reg [64:0] next_record;
    reg next_valid;
    integer i;
    always @(posedge clk) begin
        observe <= check;
        tie <= check && pending && !stop && remaining == 1 && recv_ok && rx_data != 0;
        next_phase <= stop ? STOPPED : stall ? WAITING : FETCH;
        next_result <= stop ? wait_result : stall ? NONE : ready ? EVENT : TIMEOUT;
        next_pc <= pc + (stop || stall ? 17'd0 : 17'd1);
        next_count <= stall ? budget : 0;
        next_index <= stall ? index : 0;
        next_kind <= stall ? kind : 0;
        next_enable <= stop ? 0 : enable;
        next_latch <= latch;
        for (i = 0; i < 8; i = i + 1)
            next_registers[i*16 +: 16] <= !stop && recv_ok && index == i ?
                                         rx_data : registers[i*16 +: 16];
        next_valid <= expire || (valid && !ack);
        next_record <= valid && !ack ? record :
                       expire ? {reason, pc, timestamp, pins_in, counts} : 65'd0;
    end

    always @* begin
        if (check) begin
            assert(!mem_req);
            assert(tx_push == (!stop && send_ok));
            assert(rx_pop == (!stop && recv_ok));
            if (tx_push) assert(tx_data == registers[index*16 +: 16]);
        end
        if (observe && rst_n) begin
            assert(phase == next_phase && running == (next_phase != STOPPED));
            assert(wait_result == next_result);
            assert(pc == next_pc);
            assert(remaining == next_count);
            assert({wait_kind, wait_index} == {next_kind, next_index});
            assert({enable, latch} == {next_enable, next_latch});
            assert(registers == next_registers);
            assert(valid == next_valid);
            if (valid) assert(record == next_record);
        end
    end

    // Separate reset-based query requires a real pending RECV that gets a
    // nonzero word on its last sample and resumes execution with EVENT.
    assign deadline_recv = rst_n && tie && running && phase == FETCH && wait_result == EVENT;
endmodule
`default_nettype wire
