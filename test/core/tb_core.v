`timescale 1ns/1ps
`default_nettype none
module tb_core;
    reg clk = 0;
    reg rst_n = 0;
    reg [7:0] pins_in = 0;
    reg [31:0] timestamp = 0;
    reg control_req = 0;
    reg [2:0] control_op = 0;
    reg [1:0] control_core = 0;
    reg [31:0] control_value = 0;
    wire control_ack, control_error;
    reg host_req = 0;
    reg [1:0] host_core = 0;
    reg host_write = 0, host_data_space = 0;
    reg [15:0] host_addr = 0;
    reg [31:0] host_wdata = 0;
    wire host_ack, host_error;
    wire [31:0] host_rdata;
    wire [1:0] running, program_valid, upload_active, snapshot_valid;
    wire [17:0] loaded_words;
    wire [5:0] phase;
    wire [33:0] pc, snapshot_pc;
    wire [255:0] registers;
    wire [15:0] out_latch, output_enable, owner_mask, open_drain_mask, snapshot_pins;
    wire [3:0] wait_result, mailbox_counts;
    wire [7:0] snapshot_mailbox_counts;
    wire [7:0] snapshot_cause, pins_out, pins_oe;
    wire [63:0] snapshot_timestamp;
    mpe_dual_core dut (
        .clk(clk), .rst_n(rst_n), .pins_in(pins_in), .timestamp(timestamp),
        .control_req(control_req), .control_op(control_op), .control_core(control_core),
        .control_value(control_value), .control_ack(control_ack), .control_error(control_error),
        .host_req(host_req), .host_core(host_core), .host_write(host_write),
        .host_data_space(host_data_space), .host_addr(host_addr), .host_wdata(host_wdata),
        .host_ack(host_ack), .host_error(host_error), .host_rdata(host_rdata),
        .running(running), .program_valid(program_valid), .upload_active(upload_active),
        .loaded_words(loaded_words), .phase(phase), .pc(pc), .registers(registers),
        .out_latch(out_latch), .output_enable(output_enable), .owner_mask(owner_mask),
        .open_drain_mask(open_drain_mask), .wait_result(wait_result), .mailbox_counts(mailbox_counts),
        .snapshot_valid(snapshot_valid), .snapshot_cause(snapshot_cause),
        .snapshot_pc(snapshot_pc), .snapshot_timestamp(snapshot_timestamp), .snapshot_pins(snapshot_pins),
        .snapshot_mailbox_counts(snapshot_mailbox_counts),
        .pins_out(pins_out), .pins_oe(pins_oe)
    );
    integer handle, result, ticks = 0, checks = 0, cases = 0, index, id;
    reg [767:0] vector;
    reg [255:0] actual;
    reg [63:0] other;
    string directory;
    `include "case_names.vh"
    function [255:0] core_state;
        input integer lane;
        begin
            core_state = {
                snapshot_valid[lane] ? snapshot_pins[lane*8 +: 8] : 8'b0,
                snapshot_valid[lane] ? snapshot_timestamp[lane*32 +: 32] : 32'b0,
                snapshot_valid[lane] ? snapshot_pc[lane*17 +: 17] : 17'b0,
                snapshot_valid[lane] ? snapshot_cause[lane*4 +: 4] : 4'b0,
                snapshot_valid[lane], wait_result[lane*2 +: 2],
                open_drain_mask[lane*8 +: 8], owner_mask[lane*8 +: 8],
                output_enable[lane*8 +: 8], out_latch[lane*8 +: 8], loaded_words[lane*9 +: 9],
                upload_active[lane], program_valid[lane], running[lane],
                phase[lane*3 +: 3], pc[lane*17 +: 17], registers[lane*128 +: 128]
            };
        end
    endfunction
    initial begin
        #100000000;
        $fatal(1, "CORE_RTL_FAIL watchdog");
    end
    initial begin
        if (!$value$plusargs("VECTORS=%s", directory)) directory = "reports/local/core-vectors";
        handle = $fopen({directory, "/vectors.hex"}, "r");
        if (!handle) $fatal(1, "CORE_RTL_FAIL cannot open vectors");
        // Explicit transition makes async reset deterministic before row zero.
        #1 rst_n = 1;
        #1 rst_n = 0;
        while (!$feof(handle)) begin
            result = $fscanf(handle, "%h\n", vector);
            if (result != 1) $fatal(1, "CORE_RTL_FAIL malformed vector row");
            rst_n = vector[0];
            control_req = vector[1]; control_op = vector[4:2]; control_core = vector[6:5];
            control_value = vector[38:7]; host_req = vector[39]; host_core = vector[41:40];
            host_write = vector[42]; host_data_space = vector[43]; host_addr = vector[59:44];
            host_wdata = vector[91:60]; pins_in = vector[99:92]; timestamp = vector[131:100];
            id = vector[751:736];
            #5 clk = 1;
            #1;
            ticks = ticks + 1;
            for (index = 0; index < 2; index = index + 1) begin
                actual = core_state(index);
                checks = checks + 1;
                if (actual !== vector[160 + index*256 +: 256]) begin
                    $display("CORE_RTL_FAIL case=%0s tick=%0d time=%0d core=%0d phase=%0d pc=%0d",
                             case_name(id), ticks, timestamp, index, phase[index*3 +: 3], pc[index*17 +: 17]);
                    $display(" expected=%064h", vector[160 + index*256 +: 256]);
                    $display(" actual  =%064h", actual);
                    $fatal(1);
                end
            end
            // Compare the saved counts even after an ACK or reset to detect stale state.
            other = {snapshot_mailbox_counts, mailbox_counts, pins_oe, pins_out, host_rdata,
                     host_error, host_ack, control_error, control_ack};
            checks = checks + 1;
            if (other !== vector[735:672]) begin
                $display("CORE_RTL_FAIL responses case=%0s tick=%0d expected=%016h actual=%016h",
                         case_name(id), ticks, vector[735:672], other);
                $display(" saved counts expected=%02h actual=%02h live expected=%h actual=%h",
                         vector[735:728], snapshot_mailbox_counts, vector[727:724], mailbox_counts);
                $fatal(1);
            end
            if (vector[752]) begin
                cases = cases + 1;
                $display("CASE_PASS %0s", case_name(id));
            end
            #4 clk = 0;
        end
        $fclose(handle);
        if (!cases || !ticks) $fatal(1, "CORE_RTL_FAIL empty trace");
        $display("CORE_RTL_PASS cases=%0d ticks=%0d checks=%0d", cases, ticks, checks);
        $finish;
    end
endmodule
`default_nettype wire
