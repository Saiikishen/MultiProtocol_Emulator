`timescale 1ns/1ps
`default_nettype none

// Deliberately faulty downstream bus, separate from real-SRAM system tests.
module tb_host_faults;
    reg clk=0;
    always #5 clk=~clk;
    reg rst_n=0;
    reg request_valid=0, request_bad=0, response_take=0;
    reg [343:0] request_bytes=0;
    reg [5:0] request_length=0;
    wire request_busy, response_valid;
    wire [311:0] response_bytes;
    reg [31:0] timestamp=0;
    wire control_req;
    wire [2:0] control_op;
    wire [1:0] control_core;
    wire [31:0] control_value;
    reg control_ack=0, control_error=0;
    wire host_req, host_write, host_data_space;
    wire [1:0] host_core;
    wire [15:0] host_addr;
    wire [31:0] host_wdata;
    reg host_ack=0, host_error=0;
    reg [31:0] host_rdata=0;
    reg [1:0] running=0, program_valid=0, upload_active=0, snapshot_valid=0;
    reg [17:0] loaded_words=0;
    reg [5:0] phase=0;
    reg [33:0] pc=0, snapshot_pc=0;
    reg [15:0] out_latch=0, output_enable=0, owner_mask=0, open_drain_mask=0;
    reg [3:0] wait_result=0;
    reg [7:0] snapshot_cause=0;
    reg [63:0] snapshot_timestamp=0;
    reg [15:0] snapshot_pins=0;
    reg [7:0] snapshot_mailbox_counts=0;
    integer checks=0, cases=0, control_count=0, memory_count=0;
    integer response_wait_ticks=0;
    reg [511:0] current_case="startup";
    reg [311:0] frozen_response;

    mpe_host_controller dut (
        .clk(clk), .rst_n(rst_n), .request_valid(request_valid),
        .request_bytes(request_bytes), .request_length(request_length),
        .request_bad(request_bad), .request_busy(request_busy),
        .response_valid(response_valid), .response_bytes(response_bytes),
        .response_take(response_take), .timestamp(timestamp),
        .control_req(control_req), .control_op(control_op),
        .control_core(control_core), .control_value(control_value),
        .control_ack(control_ack), .control_error(control_error),
        .host_req(host_req), .host_core(host_core), .host_write(host_write),
        .host_data_space(host_data_space), .host_addr(host_addr),
        .host_wdata(host_wdata), .host_ack(host_ack), .host_error(host_error),
        .host_rdata(host_rdata), .running(running), .program_valid(program_valid),
        .upload_active(upload_active), .loaded_words(loaded_words), .phase(phase),
        .pc(pc), .out_latch(out_latch), .output_enable(output_enable),
        .owner_mask(owner_mask), .open_drain_mask(open_drain_mask),
        .wait_result(wait_result), .mailbox_counts(4'd0), .snapshot_valid(snapshot_valid),
        .snapshot_cause(snapshot_cause), .snapshot_pc(snapshot_pc),
        .snapshot_timestamp(snapshot_timestamp), .snapshot_pins(snapshot_pins),
        .snapshot_mailbox_counts(snapshot_mailbox_counts),
        .record_valid(1'b0), .record_rule(2'd0), .record_hits(3'd0),
        .record_interval(17'd0), .record_timestamp(32'd0), .record_pins(8'd0),
        .record_pc(34'd0), .record_phase(6'd0), .record_running(2'd0),
        .record_mailbox_counts(4'd0)
    );

    always @(posedge clk or negedge rst_n) begin
        if (!rst_n) begin
            control_count <= 0;
            memory_count <= 0;
        end else begin
            if (control_req) control_count <= control_count+1;
            if (host_req) memory_count <= memory_count+1;
        end
    end

    task check;
        input condition;
        input [1023:0] reason;
        begin
            checks=checks+1;
            if (condition!==1'b1) begin
                $display("HOST_RTL_FAIL case=%0s check=%0d %0s",current_case,checks,reason);
                $fatal(1);
            end
        end
    endtask

    // Independent bit-at-a-time packet oracle, not the DUT's CRC function.
    function [15:0] wire_crc;
        input [343:0] data;
        input integer byte_length;
        reg [15:0] result;
        reg feedback;
        integer byte_index, bit_index;
        begin
            result=16'hffff;
            for (byte_index=0; byte_index<byte_length; byte_index=byte_index+1)
                for (bit_index=0; bit_index<8; bit_index=bit_index+1) begin
                    feedback=result[0]^data[byte_index*8+bit_index];
                    result=result>>1;
                    if (feedback) result=result^16'ha001;
                end
            wire_crc=result;
        end
    endfunction

    task reset_controller;
        begin
            @(negedge clk);
            rst_n=0;
            request_valid=0; response_take=0; request_bad=0;
            control_ack=0; control_error=0; host_ack=0; host_error=0;
            running=0; program_valid=0; upload_active=0; loaded_words=0;
            phase=0; pc=0; timestamp=0; out_latch=0; output_enable=0;
            owner_mask=0; open_drain_mask=0; wait_result=0;
            snapshot_valid=0; snapshot_cause=0; snapshot_pc=0;
            snapshot_timestamp=0; snapshot_pins=0; snapshot_mailbox_counts=0;
            #1;
            check(!response_valid && !request_busy && !control_req && !host_req,
                  "reset did not flush controller outputs");
            repeat (3) @(negedge clk);
            rst_n=1;
            repeat (2) begin @(posedge clk); #1; end
        end
    endtask

    task submit;
        input [7:0] seq, command, core;
        input [15:0] address;
        input [7:0] count;
        input [255:0] payload;
        input integer payload_length;
        reg [343:0] packet;
        reg [15:0] crc;
        begin
            packet=0;
            packet[0 +: 8]=8'ha5;
            packet[8 +: 8]=8'h01;
            packet[16 +: 8]=seq;
            packet[24 +: 8]=command;
            packet[32 +: 8]=core;
            packet[40 +: 16]=address;
            packet[56 +: 8]=count;
            packet[64 +: 8]=payload_length;
            packet[72 +: 256]=payload;
            crc=wire_crc(packet,9+payload_length);
            packet[(9+payload_length)*8 +: 16]=crc;
            @(negedge clk);
            request_bytes=packet;
            request_length=11+payload_length;
            request_valid=1;
            @(negedge clk);
            request_valid=0;
        end
    endtask

    task expect_response;
        input [7:0] seq, status;
        integer ticks, length, padding;
        reg [15:0] crc;
        begin
            ticks=0;
            while (response_valid!==1'b1 && ticks<160) begin
                @(posedge clk); #1;
                ticks=ticks+1;
            end
            response_wait_ticks=ticks;
            check(response_valid===1'b1,"response did not complete within 160 system edges");
            check(request_busy===1'b1,"pending response must keep controller busy");
            check(response_bytes[0 +: 16]===16'h015a,"response header");
            check(response_bytes[16 +: 8]===seq,"response sequence");
            check(response_bytes[24 +: 8]===status,"response status");
            length=response_bytes[32 +: 8];
            check(length<=32,"response length exceeds capacity");
            crc=wire_crc({32'd0,response_bytes},5+length);
            check(response_bytes[(5+length)*8 +: 16]===crc,"response CRC");
            for (padding=7+length; padding<39; padding=padding+1)
                check(response_bytes[padding*8 +: 8]===8'd0,"response zero padding");
            if (status!=0)
                check(length==0,"error response must have no payload");
        end
    endtask

    task consume;
        begin
            @(negedge clk); response_take=1;
            @(negedge clk); response_take=0;
            #1;
            check(!response_valid && !request_busy,"response fetch did not release controller");
        end
    endtask

    task await_control;
        integer ticks;
        begin
            ticks=0;
            while (control_req!==1'b1 && ticks<100) begin
                @(posedge clk); #1; ticks=ticks+1;
            end
            check(control_req===1'b1,"expected control request missing");
            check(host_req===1'b0,"control and memory requests overlap");
        end
    endtask

    task await_memory;
        integer ticks;
        begin
            ticks=0;
            while (host_req!==1'b1 && ticks<100) begin
                @(posedge clk); #1; ticks=ticks+1;
            end
            check(host_req===1'b1,"expected memory request missing");
            check(control_req===1'b0,"memory and control requests overlap");
        end
    endtask

    task no_more_requests;
        input integer controls, memories;
        integer tick;
        begin
            for (tick=0; tick<24; tick=tick+1) begin
                @(posedge clk); #1;
                check(!control_req && !host_req,"request issued after completed failure");
                check(control_count==controls && memory_count==memories,"bus request repeated or continued");
            end
        end
    endtask

    task passed;
        begin
            cases=cases+1;
            $display("CASE_PASS %0s",current_case);
        end
    endtask

    initial begin
        current_case="controller_partial_read_error_discards_payload";
        reset_controller;
        submit(8'h48,8'h21,0,16'd5,2,0,0);
        await_memory;
        @(negedge clk); host_rdata=32'hbeef1234; host_ack=1;
        @(negedge clk); host_ack=0;
        await_memory;
        @(negedge clk); host_error=1;
        @(negedge clk); host_error=0;
        expect_response(8'h48,16);
        no_more_requests(0,2);
        consume;
        submit(8'h49,8'h21,0,16'd8,1,0,0);
        await_memory;
        @(negedge clk); host_rdata=32'h5555deed; host_ack=1;
        @(negedge clk); host_ack=0;
        expect_response(8'h49,0);
        check(response_bytes[32 +: 8]===2 && response_bytes[40 +: 16]===16'hdeed,
              "clean one-word read after discarded partial response");
        consume;
        passed;

        // An unacknowledged STOP must time out without repeating its pulse.
        current_case="controller_missing_control_ack";
        reset_controller;
        submit(8'h10,8'h32,0,0,0,0,0);
        await_control;
        check(control_op==4 && control_core==0 && control_value==0,"STOP bus fields");
        expect_response(8'h10,16);
        check(response_wait_ticks<=24,"control timeout exceeded 16 wait edges plus response encoding");
        no_more_requests(1,0);
        passed;

        current_case="controller_control_error";
        reset_controller;
        submit(8'h20,8'h32,0,0,0,0,0);
        await_control;
        @(posedge clk); #1;
        @(negedge clk); control_error=1;
        @(negedge clk); control_error=0;
        expect_response(8'h20,16);
        no_more_requests(1,0);
        passed;

        current_case="controller_missing_memory_ack";
        reset_controller;
        submit(8'h30,8'h20,0,16'd10,2,256'h56781234,4);
        await_memory;
        check(host_core==0 && host_write && host_data_space && host_addr==10 &&
              host_wdata==32'h1234,"first data-write fields");
        expect_response(8'h30,16);
        check(response_wait_ticks<=24,"memory timeout exceeded 16 wait edges plus response encoding");
        no_more_requests(0,1);
        passed;

        current_case="controller_memory_error_after_one_write";
        reset_controller;
        // Emulate an accepted BEGIN so the controller tracks a two-word image.
        submit(8'h40,8'h10,0,0,0,256'd2,4);
        await_control;
        check(control_op==0,"BEGIN bus operation");
        @(posedge clk); #1; upload_active=2'b01;
        @(negedge clk); control_ack=1;
        @(negedge clk); control_ack=0;
        expect_response(8'h40,0);
        consume;
        submit(8'h41,8'h11,0,0,2,256'h9abcdef012345678,8);
        await_memory;
        check(host_write && !host_data_space && host_addr==0 &&
              host_wdata==32'h12345678,"first program-word fields");
        @(posedge clk); #1;
        @(negedge clk); host_ack=1;
        @(negedge clk); host_ack=0;
        await_memory;
        check(host_write && !host_data_space && host_addr==1 &&
              host_wdata==32'h9abcdef0,"second program-word fields");
        @(posedge clk); #1;
        @(negedge clk); host_error=1;
        @(negedge clk); host_error=0;
        expect_response(8'h41,16);
        no_more_requests(1,2);
        consume;
        submit(8'h42,8'h13,0,0,0,0,0);
        expect_response(8'h42,0);
        check(response_bytes[32 +: 8]==10 && response_bytes[40 +: 64]===64'd0 &&
              response_bytes[104 +: 16]===16'hffff,"failed upload retained active tracking");
        consume;
        submit(8'h43,8'h11,0,0,1,256'h12345678,4);
        expect_response(8'h43,9);
        no_more_requests(1,2);
        passed;

        current_case="controller_pending_response_immutable";
        reset_controller;
        timestamp=32'h12345678;
        submit(8'h50,8'h01,0,0,0,0,0);
        expect_response(8'h50,0);
        check(response_bytes[32 +: 8]==24 &&
              response_bytes[136 +: 32]===32'h12345678,"coherent STATUS timestamp");
        frozen_response=response_bytes;
        // Deliberately violate upstream admission while a response is pending.
        // The controller must not accept it or reread its live status inputs.
        @(negedge clk);
        running=3; program_valid=3; timestamp=32'h87654321;
        pc=34'h123456789; out_latch=16'habcd; snapshot_valid=3;
        submit(8'h51,8'h32,0,0,0,0,0);
        repeat (24) begin
            @(posedge clk); #1;
            check(response_valid && response_bytes===frozen_response,"pending response changed");
            check(!control_req && !host_req,"pending command re-executed");
        end
        expect_response(8'h50,0);
        no_more_requests(0,0);
        consume;
        submit(8'h52,8'h00,8'hff,0,0,0,0);
        expect_response(8'h52,0);
        passed;

        current_case="controller_reset_and_recovery";
        reset_controller;
        submit(8'h60,8'h20,0,16'd1,1,256'h7654,2);
        await_memory;
        @(posedge clk); #1;
        // Reset while awaiting the first memory acknowledgment.
        reset_controller;
        no_more_requests(0,0);
        check(!response_valid && !request_busy,"canceled operation produced a delayed response");
        submit(8'h61,8'h00,8'hff,0,0,0,0);
        expect_response(8'h61,0);
        check(response_bytes[32 +: 8]==16 &&
              response_bytes[40 +: 64]===64'h1008020204200201,"INFO recovery payload");
        // Reset also discards an already published, unconsumed response.
        reset_controller;
        submit(8'h62,8'h00,8'hff,0,0,0,0);
        expect_response(8'h62,0);
        consume;
        passed;

        current_case="controller_mailbox_clear_requires_ack";
        reset_controller;
        running=2'b10;
        submit(8'h70,8'h51,8'hff,0,0,0,0);
        expect_response(8'h70,6);
        no_more_requests(0,0);
        consume;
        running=0;
        submit(8'h71,8'h51,8'hff,0,0,0,0);
        await_control;
        check(control_op===7 && control_core===3 && control_value===0,"global clear bus fields");
        expect_response(8'h71,16);
        check(response_wait_ticks<=24,"mailbox clear did not report missing ACK in time");
        no_more_requests(1,0);
        consume;
        passed;

        current_case="controller_invalid_snapshot_masks_stale_counts";
        reset_controller;
        // Supply distinct records on the two lanes, even when valid is low.
        running=3; snapshot_valid=2'b10;
        snapshot_timestamp={32'hffffffff,32'h00000000};
        snapshot_pins=16'hc33c; snapshot_pc={17'd17,17'd6}; snapshot_cause=8'h81;
        snapshot_mailbox_counts={2'd2,2'd0,2'd1,2'd2};
        submit(8'h80,8'h42,0,0,0,0,0);
        expect_response(8'h80,0);
        check(response_bytes[32 +: 8]===14 && response_bytes[40 +: 112]===112'd0,
              "invalid source masks all stale fields including the FIFO counts");
        consume;
        submit(8'h81,8'h42,1,0,0,0,0);
        expect_response(8'h81,0);
        check(response_bytes[32 +: 8]===14 && response_bytes[40 +: 112]===
              {8'd2,8'd0,32'hffffffff,32'd17,8'hc3,8'd1,8'd8,8'd1},
              "core 1 record at the last tick before wrap");
        consume;
        snapshot_valid=2'b11;
        submit(8'h82,8'h42,0,0,0,0,0);
        expect_response(8'h82,0);
        check(response_bytes[32 +: 8]===14 && response_bytes[40 +: 112]===
              {8'd1,8'd2,32'h00000000,32'd6,8'h3c,8'd0,8'd1,8'd1},
              "zero timestamp remains a valid core 0 record after wrap");
        no_more_requests(0,0);
        consume;
        passed;

        $display("HOST_RTL_PASS cases=%0d checks=%0d",cases,checks);
        $finish;
    end

    initial begin
        #2000000;
        $display("HOST_RTL_FAIL watchdog");
        $fatal(1);
    end
endmodule

`default_nettype wire
