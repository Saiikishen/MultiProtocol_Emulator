// SPDX-License-Identifier: Apache-2.0
// Measure actual FIFO transfers at the dual-core boundary. No SPI or model inputs.
`timescale 1ns/1ps
`default_nettype none

module tb_mailbox_timing;
    localparam BEGIN_IMAGE = 0, COMMIT_IMAGE = 1, CONFIG_PINS = 2, START_BOTH = 6;
    localparam FETCH = 1, EXEC = 2, WAITING = 4;
    localparam WAIT_PIN = 8'h16, SEND = 8'h1d, RECV = 8'h1e;

    reg clk = 0, rst_n = 1, control_req = 0, host_req = 0;
    reg [2:0] control_op = 0;
    reg [1:0] core = 0;
    reg [31:0] timestamp = 0, control_value = 0, host_wdata = 0;
    reg [15:0] host_addr = 0;
    wire control_ack, control_error, host_ack, host_error;
    wire [1:0] running, snapshot_valid;
    wire [7:0] snapshot_cause;
    wire [5:0] phase;
    wire [3:0] wait_result, counts;
    wire [255:0] registers;

    mpe_dual_core dut (
        .clk(clk), .rst_n(rst_n), .pins_in(8'd0), .timestamp(timestamp),
        .control_req(control_req), .control_op(control_op), .control_core(core),
        .control_value(control_value), .control_ack(control_ack), .control_error(control_error),
        .host_req(host_req), .host_core(core), .host_write(1'b1), .host_data_space(1'b0),
        .host_addr(host_addr), .host_wdata(host_wdata), .host_ack(host_ack), .host_error(host_error),
        .running(running), .phase(phase), .registers(registers), .wait_result(wait_result),
        .mailbox_counts(counts), .snapshot_valid(snapshot_valid), .snapshot_cause(snapshot_cause)
    );

    integer file_id, case_id, cases, limit, words0, words1;
    task cycle;
        begin
            #25 clk = 1;
            #1;
            if ({control_ack, host_ack, control_error, host_error} !== {control_req, host_req, 2'b00})
                $fatal(1, "Bad loader response in case %0d", case_id);
            if (^{running, phase, wait_result, counts, snapshot_valid, snapshot_cause} === 1'bx)
                $fatal(1, "Unknown core state in case %0d tick %0d", case_id, timestamp);
            #24 clk = 0;
        end
    endtask

    task command(input [2:0] op, input [31:0] value);
        begin
            control_req = 1;
            control_op = op;
            control_value = value;
            cycle;
            control_req = 0;
        end
    endtask

    task upload(input [1:0] target, input integer words);
        begin
            core = target;
            command(BEGIN_IMAGE, 0);
            host_req = 1;
            for (host_addr = 0; host_addr < words; host_addr = host_addr + 1) begin
                if ($fscanf(file_id, "%h", host_wdata) != 1 || ^host_wdata === 1'bx)
                    $fatal(1, "Missing program word in case %0d", case_id);
                cycle;
            end
            host_req = 0;
            command(COMMIT_IMAGE, words);
            command(CONFIG_PINS, 1 << target);
        end
    endtask

    // Count accepted words independently in each sender's direction. Test
    // readiness against the old depth before applying either transfer.
    reg [1:0] depth [0:1];
    task check_fifo(input integer sender, input reg put, input reg take);
        begin
            if ((put && depth[sender] == 2) || (take && depth[sender] == 0))
                $fatal(1, "Illegal FIFO transfer case %0d sender %0d tick %0d", case_id, sender, timestamp);
            if (put && !take) depth[sender] = depth[sender] + 1;
            if (take && !put) depth[sender] = depth[sender] - 1;
            if (counts[2*sender +: 2] !== depth[sender])
                $fatal(1, "Wrong FIFO depth case %0d sender %0d tick %0d", case_id, sender, timestamp);
        end
    endtask

    // Remember the issued instruction during stalls. Capture the old head
    // before the rising edge, including a simultaneous replacement at depth 1.
    reg [31:0] instruction [0:1];
    task measure;
        integer i;
        reg [5:0] old_phase;
        reg [1:0] push, pop;
        reg [31:0] data, heads;
        reg [7:0] op;
        reg [15:0] received;
        begin
            timestamp = timestamp + 1;
            old_phase = phase;
            for (i = 0; i < 2; i = i + 1)
                if (phase[i*3 +: 3] == EXEC) instruction[i] = dut.mem_rdata[i*32 +: 32];
            push = {dut.cores[1].push, dut.cores[0].push};
            pop = dut.rx_pop;
            heads = dut.mailbox_heads;
            data = {dut.cores[1].tx_data, dut.cores[0].tx_data};
            if (^{push, pop} === 1'bx) $fatal(1, "Unknown mailbox handshake");
            cycle;
            for (i = 0; i < 2; i = i + 1) begin
                check_fifo(i, push[i], pop[1-i]);
                op = instruction[i][31:24];
                if (snapshot_valid[i] && snapshot_cause[i*4 +: 4] != 8 && snapshot_cause[i*4 +: 4] != 9)
                    $fatal(1, "Unexpected snapshot in case %0d core %0d tick %0d", case_id, i, timestamp);
                if (push[i]) begin
                    if (pop[i] || op !== SEND || wait_result[i*2 +: 2] != 1)
                        $fatal(1, "Bad push");
                    $display("%0d %0d send %0d", timestamp, i, data[i*16 +: 16]);
                end else if (pop[i]) begin
                    received = heads[(1-i)*16 +: 16];
                    if (op !== RECV || wait_result[i*2 +: 2] != 1 || ^received === 1'bx ||
                        registers[i*128 + instruction[i][22:20]*16 +: 16] !== received)
                        $fatal(1, "Bad receive or writeback");
                    $display("%0d %0d recv %0d", timestamp, i, received);
                end else if (old_phase[i*3 +: 3] != 0 && !running[i]) begin
                    if (old_phase[i*3 +: 3] != EXEC || instruction[i] !== 32'h01000000)
                        $fatal(1, "Non-HALT stop in case %0d core %0d tick %0d", case_id, i, timestamp);
                    $display("%0d %0d halt 0", timestamp, i);
                end else if ((old_phase[i*3 +: 3] == EXEC || old_phase[i*3 +: 3] == WAITING) &&
                             phase[i*3 +: 3] == FETCH) begin
                    // wait_result persists across non-wait instructions and
                    // first-fault snapshots do not change on repeated timeouts.
                    if (op == WAIT_PIN && wait_result[i*2 +: 2] == 2)
                        $fatal(1, "Unexpected GPIO timeout");
                    if (op == SEND || op == RECV) begin
                        if (wait_result[i*2 +: 2] != 2 || !snapshot_valid[i])
                            $fatal(1, "Missing mailbox timeout");
                        if (op == SEND) $display("%0d %0d timeout_send 0", timestamp, i);
                        else $display("%0d %0d timeout_recv 0", timestamp, i);
                    end
                end
            end
        end
    endtask

    initial begin
        file_id = $fopen("mailbox_cases.txt", "r");
        if (!file_id || $fscanf(file_id, "%d", cases) != 1) $fatal(1, "Missing mailbox cases");
        for (case_id = 0; case_id < cases; case_id = case_id + 1) begin
            if ($fscanf(file_id, "%d%d%d", words0, words1, limit) != 3)
                $fatal(1, "Missing case %0d", case_id);
            rst_n = 0;
            cycle;
            rst_n = 1;
            upload(0, words0);
            upload(1, words1);
            core = 3;
            timestamp = 0;
            command(START_BOTH, 0);
            if (running !== 2'b11 || counts !== 0 || snapshot_valid !== 0) $fatal(1, "Bad start");
            depth[0] = 0;
            depth[1] = 0;
            while (running != 0 && timestamp < limit) measure;
            if (running != 0) $fatal(1, "Case %0d exceeded %0d ticks", case_id, limit);
            $display("END %0d", case_id);
        end
        $fclose(file_id);
        $display("MAILBOX_TIMING_PASS");
        $finish(0);
    end
endmodule
`default_nettype wire
