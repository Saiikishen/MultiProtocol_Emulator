// SPDX-License-Identifier: Apache-2.0
// Production core, public ports only, synchronous instruction responder.
`timescale 1ns/1ps
`default_nettype none
module tb_wait_bounds;
    localparam LOW = 0, HIGH = 1, SEND = 2, RECV = 3;
    localparam ABSENT = 0, EARLY = 1, ON_TIME = 2, LATE = 3, CANCEL = 4;
    localparam FETCH = 1, EXEC = 2, WAITING = 4;
    localparam [31:0] FIRST = 32'hffff0001;  // FIRST + 65535 wraps to zero

    reg clk = 0, rst_n = 0, control_req = 0;
    reg [2:0] control_op = 0;
    reg [31:0] timestamp, control_value = 0, instruction;
    reg [7:0] pins;
    reg [3:0] counts;
    reg [15:0] incoming;
    reg mem_ack = 0;
    reg [31:0] mem_rdata;
    wire control_ack, control_error, running, mem_req, mem_write, mem_data_space;
    wire [15:0] mem_addr, tx_data;
    wire [16:0] pc, saved_pc;
    wire [127:0] registers;
    wire [2:0] phase;
    wire [1:0] result;
    wire [7:0] latch, enables, saved_pins;
    wire tx_push, rx_pop, valid;
    wire [3:0] cause, saved_counts;
    wire [31:0] saved_time;

    mpe_core dut (
        .clk(clk), .rst_n(rst_n), .timestamp(timestamp), .pins_in(pins),
        .mailbox_counts(counts), .peer_owner_mask(8'd0),
        .tx_ready(counts[1:0] < 2), .tx_push(tx_push), .tx_data(tx_data),
        .rx_valid(counts[3:2] != 0), .rx_pop(rx_pop), .rx_data(incoming),
        .control_req(control_req), .control_op(control_op), .control_value(control_value),
        .control_ack(control_ack), .control_error(control_error),
        .mem_req(mem_req), .mem_write(mem_write), .mem_data_space(mem_data_space),
        .mem_addr(mem_addr), .mem_ack(mem_ack), .mem_error(1'b0), .mem_rdata(mem_rdata),
        .running(running), .pc(pc), .phase(phase), .wait_result(result), .registers(registers),
        .out_latch(latch), .output_enable(enables), .snapshot_valid(valid),
        .snapshot_cause(cause), .snapshot_pc(saved_pc), .snapshot_timestamp(saved_time),
        .snapshot_pins(saved_pins), .snapshot_mailbox_counts(saved_counts)
    );

    always @(posedge clk) begin
        mem_ack <= mem_req;
        mem_rdata <= 32'hffffffff;  // no valid instruction while stalled
        if (rst_n && mem_req !== (running && phase == FETCH))
            $fatal(1, "Unexpected memory access or missing fetch at %h", timestamp);
        if (mem_req) begin
            if ({mem_write, mem_data_space} !== 0 || mem_addr !== pc[15:0])
                $fatal(1, "Wrong fetch at %h", timestamp);
            case (mem_addr)
                0: mem_rdata <= 32'h0260a55a;  // LDI R6, 0xa55a
                1: mem_rdata <= 32'h1b010000;  // PIN 0, HIGH
                2: mem_rdata <= instruction;
                3: mem_rdata <= 32'h01000000;  // HALT
                default: $fatal(1, "Fetch outside program");
            endcase
        end
    end

    // Observe transfer strobes before each active edge of the 20 MHz clock.
    task tick(input reg push, input reg pop);
        begin
            #24;
            if ({tx_push, rx_pop} !== {push, pop} || (push && tx_data !== 16'ha55a))
                $fatal(1, "Unexpected mailbox transfer or payload at %h", timestamp);
            #1 clk = 1;
            #1;
            if ({control_ack, control_error} !== {control_req, 1'b0})
                $fatal(1, "Bad control response at %h", timestamp);
            #24 clk = 0;
            timestamp = timestamp + 1;
        end
    endtask

    task command(input [2:0] op, input [31:0] value);
        begin
            control_req = 1;
            control_op = op;
            control_value = value;
            tick(0, 0);
            control_req = 0;
        end
    endtask

    task run_case(input integer op, input integer limit, input integer scenario);
        integer offset, decision;
        reg hit, stop, success;
        reg [1:0] expected_result;
        reg [3:0] expected_cause;
        reg [127:0] expected_regs;
        reg [31:0] decided_at;
        reg [7:0] decision_pins;
        reg [3:0] decision_counts;
        begin
            case (op)
                LOW:  instruction = {16'h1660, limit[15:0]};  // WAIT 6, LOW
                HIGH: instruction = {16'h1661, limit[15:0]};  // WAIT 6, HIGH
                SEND: instruction = {16'h1d60, limit[15:0]};  // SEND R6
                RECV: instruction = {16'h1e60, limit[15:0]};  // RECV R6
            endcase
            rst_n = 0;
            timestamp = FIRST - 10;
            pins = 0;
            counts = 0;
            incoming = 0;
            tick(0, 0);
            rst_n = 1;
            command(0, 0);  // BEGIN
            command(1, 4);  // COMMIT
            command(2, 1);  // own GPIO 0
            command(3, 0);  // START
            repeat (5) tick(0, 0);
            if (timestamp !== FIRST || pc !== 2 || phase !== EXEC)
                $fatal(1, "Did not reach wait EXEC at the expected timestamp");

            decision = limit - (scenario == EARLY);
            success = scenario == EARLY || scenario == ON_TIME;
            stop = scenario == CANCEL;
            expected_result = stop ? 0 : success ? 1 : 2;
            expected_cause = stop || success ? 0 : op == SEND ? 8 : op == RECV ? 9 : 1;
            expected_regs = {16'd0, 16'ha55a, 96'd0};
            // Offset zero is EXEC. Check through HALT and one more edge.
            for (offset = 0; offset <= decision + 3; offset = offset + 1) begin
                hit = scenario != ABSENT && offset == decision + (scenario == LATE);
                pins = {1'b1, op == LOW ? !hit : op == HIGH ? hit : 1'b0, timestamp[5:0]};
                counts[1:0] = op == SEND ? (hit ? 1 : 2) : 0;
                counts[3:2] = op == RECV ? (hit ? 1 : 0) : 2;
                incoming = hit ? 16'h3cc3 : 16'hdead;
                if (offset == decision) begin
                    decided_at = timestamp;
                    decision_pins = pins;
                    decision_counts = counts;
                    if (success && op == RECV) expected_regs[111:96] = incoming;
                end
                control_req = stop && offset == decision;
                control_op = 4;
                control_value = 0;
                tick(hit && success && op == SEND, hit && success && op == RECV);
                if (registers !== expected_regs || latch !== 1)
                    $fatal(1, "Register or output latch mismatch after sample %d", offset);
                if (offset < decision) begin
                    if (running !== 1 || phase !== WAITING || pc !== 2 || enables !== 1 ||
                            result !== 0 || valid !== 0)
                        $fatal(1, "Early decision or incorrect stall after sample %d", offset);
                end else begin
                    if (result !== expected_result || valid !== (expected_cause != 0) ||
                            cause !== expected_cause || pc !== (stop ? 2 : 3))
                        $fatal(1, "Wrong decision after sample %d", offset);
                    if (valid && (saved_time !== decided_at || saved_pc !== 2 ||
                            saved_pins !== decision_pins || saved_counts !== decision_counts))
                        $fatal(1, "Wrong saved timeout context at %h", decided_at);
                    if (stop || offset >= decision + 2) begin
                        if ({running, phase, enables} !== 0)
                            $fatal(1, "STOP or HALT did not release outputs");
                    end else if (running !== 1 || phase !== (offset == decision ? FETCH : EXEC) ||
                                 enables !== 1)
                        $fatal(1, "Expected HALT fetch and execution after decision");
                end
            end
            $display("PASS %0d %0d %0d %08h %0d %0d", op, limit, scenario, decided_at, result, cause);
        end
    endtask

    integer operation, test_id;
    initial begin
        for (operation = LOW; operation <= RECV; operation = operation + 1) begin
            for (test_id = ABSENT; test_id <= CANCEL; test_id = test_id + 1) begin
                run_case(operation, 65535, test_id);
                if (test_id != EARLY && test_id != CANCEL)
                    run_case(operation, 0, test_id);
            end
        end
        $finish;
    end
endmodule
`default_nettype wire
