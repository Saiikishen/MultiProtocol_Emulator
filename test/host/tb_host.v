`timescale 1ns/1ps
`default_nettype none

// Independent pin-level host driver. Programs and RAM are written only over SPI.
module tb_host;
    reg clk = 0;
    always #5 clk = !clk;
    reg rst_n = 0, ena = 1;
    reg host_cs_n = 1, host_sck = 0, host_mosi = 0;
    reg [7:0] pins_in = 8'hff;
    wire host_miso, host_ready;
    wire [7:0] pins_out, pins_oe;
    mpe_system dut (
        .clk(clk), .rst_n(rst_n), .ena(ena),
        .host_cs_n(host_cs_n), .host_sck(host_sck), .host_mosi(host_mosi),
        .host_miso(host_miso), .host_ready(host_ready),
        .pins_in(pins_in), .pins_out(pins_out), .pins_oe(pins_oe)
    );

    reg [7:0] tx [0:599];
    reg [7:0] rx [0:599];
    reg [7:0] payload [0:31];
    reg [7:0] saved [0:39];
    reg [31:0] program_words [0:255];
    integer sequence_number = 0, packet_sequence = 0, packet_length = 0;
    integer checks = 0, cases = 0, half_period = 80;
    // The rising clk edge is 5 ns after the falling edge. Keep the serial
    // stimulus one simulator tick away from coincident sampling edges.
    realtime phase_offset = 4.999;
    integer i, j, k, before_starts0, before_starts1;
    integer start_count0 = 0, start_count1 = 0;
    integer edge_count = 0, last_edge_tick = 0, interval;
    reg [1:0] old_running = 0;
    reg monitor_gpio = 0, last_pin = 0, dual_start_expected = 0;
    reg [15:0] image_crc, value_crc;
    reg [31:0] captured_timestamp;
    reg [191:0] status_history [0:65535];
    reg [191:0] status_sample;
    string current_case = "initialization";

    task check(input condition, input string detail);
        begin
            checks = checks + 1;
            if (condition !== 1'b1) begin
                $display("HOST_RTL_FAIL case=%s check=%0d time=%0t detail=%s", current_case, checks, $time, detail);
                $fatal(1);
            end
        end
    endtask

    task finish_case;
        begin
            cases = cases + 1;
            $display("CASE_PASS %s", current_case);
        end
    endtask

    // Before each state-update edge, retain the entire possible STATUS payload.
    // The returned timestamp selects this independent history for coherent-read tests.
    always @(posedge clk) begin
        status_sample = 0;
        status_sample[7:0] = {7'd0,dut.running[0]};
        status_sample[15:8] = {7'd0,dut.program_valid[0]};
        status_sample[23:16] = {5'd0,dut.phase[2:0]};
        status_sample[31:24] = {6'd0,dut.wait_result[1:0]};
        status_sample[63:32] = {15'd0,dut.pc[16:0]};
        status_sample[95:64] = {23'd0,dut.loaded_words[8:0]};
        status_sample[127:96] = dut.timestamp;
        status_sample[135:128] = dut.owner_mask[7:0];
        status_sample[143:136] = dut.open_drain_mask[7:0];
        status_sample[151:144] = dut.out_latch[7:0];
        status_sample[159:152] = dut.output_enable[7:0];
        status_sample[167:160] = {7'd0,dut.upload_active[0]};
        status_sample[175:168] = {7'd0,dut.snapshot_valid[0]};
        status_history[dut.timestamp[15:0]] = status_sample;
        #1;
        if (dut.running[0] && !old_running[0]) start_count0 = start_count0 + 1;
        if (dut.running[1] && !old_running[1]) start_count1 = start_count1 + 1;
        if (dual_start_expected && dut.running != 0 && old_running == 0) begin
            check(dut.running === 2'b11, "START_BOTH begins both engines on one edge");
            dual_start_expected = 0;
        end
        old_running = dut.running;
        if (monitor_gpio && pins_oe[0] && pins_out[0] != last_pin) begin
            if (edge_count != 0) begin
                interval = dut.timestamp - last_edge_tick;
                check(interval == (last_pin ? 18 : 20), "host traffic preserves 18/20-tick loop pin intervals");
            end
            last_edge_tick = dut.timestamp;
            last_pin = pins_out[0];
            edge_count = edge_count + 1;
        end
    end

    function [15:0] crc_byte(input [15:0] initial_crc, input [7:0] value);
        integer bit_index;
        reg [15:0] result;
        begin
            result = initial_crc ^ {8'd0,value};
            for (bit_index=0; bit_index<8; bit_index=bit_index+1)
                result = result[0] ? (result >> 1) ^ 16'ha001 : result >> 1;
            crc_byte = result;
        end
    endfunction

    task clear_payload;
        integer index;
        begin
            for (index=0; index<32; index=index+1) payload[index] = 0;
        end
    endtask

    task payload_u32(input [31:0] value);
        begin
            clear_payload();
            payload[0]=value[7:0]; payload[1]=value[15:8];
            payload[2]=value[23:16]; payload[3]=value[31:24];
        end
    endtask

    task reset_system;
        begin
            monitor_gpio = 0;
            dual_start_expected = 0;
            host_cs_n = 1; host_sck = 0; host_mosi = 0;
            rst_n = 0; ena = 1; pins_in = 8'hff;
            #31;
            check(pins_oe === 0 && host_ready === 0 && host_miso === 0, "reset releases pins and host outputs");
            rst_n = 1;
            repeat (12) @(negedge clk);
            check(dut.running === 0 && dut.program_valid === 0, "reset invalidates both images");
            clear_payload();
        end
    endtask

    // Exercise both sources of reset. A 10 ns test clock and 1 ps precision
    // put each release and data transition just outside an active clock edge.
    task check_release_and_gpio(input use_disable, input realtime offset);
        begin
            @(negedge clk); #1;
            if (use_disable) ena=0; else rst_n=0;
            #1;
            check(dut.system_rst_n===0 && dut.timestamp===0 && dut.pin_sync===0,
                  "reset clears system state before the next sampling edge");
            check({host_ready,host_miso,pins_oe,pins_out}===18'd0,
                  "reset and disable both force external outputs idle");
            pins_in=8'ha5;
            repeat (3) @(negedge clk);
            #(offset);
            if (use_disable) ena=1; else rst_n=1;
            @(posedge clk); #1;
            check(dut.system_rst_n===0 && dut.timestamp===0 && dut.pin_sync===0,
                  "first release edge still holds the system in reset");
            @(posedge clk); #1;
            check(dut.system_rst_n===1 && dut.timestamp===0 && dut.pin_sync===0,
                  "second release edge frees reset before the first active tick");
            @(posedge clk); #1;
            check(dut.timestamp===1 && dut.pin_sync===0,
                  "new GPIO data cannot bypass the input synchronizer");
            @(posedge clk); #1;
            check(dut.timestamp===2 && dut.pin_sync===8'ha5,
                  "GPIO data reaches the cores on the second active tick");

            @(negedge clk); #(offset);
            pins_in=8'h5a;
            @(posedge clk); #1;
            check(dut.pin_sync===8'ha5,"first sample retains the previous GPIO byte");
            @(posedge clk); #1;
            check(dut.pin_sync===8'h5a,"all eight GPIO lanes update after two samples");
        end
    endtask

    task make_packet(input [7:0] command, input [7:0] core,
                     input [15:0] address, input [7:0] count, input integer length);
        integer index;
        reg [15:0] crc;
        begin
            packet_sequence = sequence_number & 255;
            sequence_number = sequence_number + 1;
            tx[0]=8'ha5; tx[1]=1; tx[2]=packet_sequence;
            tx[3]=command; tx[4]=core; tx[5]=address[7:0]; tx[6]=address[15:8];
            tx[7]=count; tx[8]=length;
            for (index=0; index<length; index=index+1) tx[9+index]=payload[index];
            crc=16'hffff;
            for (index=0; index<9+length; index=index+1) crc=crc_byte(crc,tx[index]);
            tx[9+length]=crc[7:0]; tx[10+length]=crc[15:8];
            packet_length=11+length;
        end
    endtask

    task start_window;
        begin
            host_sck=0; host_mosi=0;
            @(negedge clk); #(phase_offset);
            // transfer_bit already waits a full half-period before SCK rises.
            host_cs_n=0;
        end
    endtask

    task transfer_bit(input value, output sampled);
        begin
            host_mosi=value;
            #(half_period);
            host_sck=1;
            #1; sampled=host_miso;
            #(half_period-1);
            host_sck=0;
        end
    endtask

    task transfer_byte(input [7:0] value, output [7:0] sampled);
        integer bit_index;
        reg bit_value;
        begin
            sampled=0;
            for (bit_index=7; bit_index>=0; bit_index=bit_index-1) begin
                transfer_bit(value[bit_index],bit_value);
                sampled[bit_index]=bit_value;
            end
        end
    endtask

    task end_window;
        begin
            #80;
            host_cs_n=1; host_mosi=0;
            #80;
            check(host_miso === 0, "MISO is zero outside selection");
        end
    endtask

    task exchange_window(input integer byte_count, input integer partial_bits);
        integer index, bit_index;
        reg ignored;
        begin
            start_window();
            for (index=0; index<byte_count; index=index+1) transfer_byte(tx[index],rx[index]);
            for (bit_index=0; bit_index<partial_bits; bit_index=bit_index+1)
                transfer_bit(1'b1,ignored);
            end_window();
        end
    endtask

    task wait_ready;
        integer timeout;
        begin
            timeout=0;
            while (host_ready !== 1'b1 && timeout<1000) begin
                @(negedge clk); timeout=timeout+1;
            end
            check(host_ready === 1'b1, "bounded request processing produces READY");
        end
    endtask

    task check_response(input [7:0] expected_status, input integer expected_length);
        integer index;
        reg [15:0] crc;
        begin
            check(rx[0]===0 && rx[1]===8'h5a && rx[2]===1, "response marker/magic/version");
            check(rx[3]===packet_sequence[7:0], "response sequence correlation");
            if (rx[4] !== expected_status)
                $display(" RESPONSE expected_status=%0d actual=%0d seq=%0d",expected_status,rx[4],packet_sequence);
            check(rx[4]===expected_status, "response status");
            check(rx[5]===expected_length[7:0], "response payload length");
            crc=16'hffff;
            for (index=1; index<6+expected_length; index=index+1) crc=crc_byte(crc,rx[index]);
            check({rx[7+expected_length],rx[6+expected_length]}===crc, "independent response CRC");
            for (index=8+expected_length; index<40; index=index+1)
                check(rx[index]===0, "zero response padding");
        end
    endtask

    task fetch_response(input [7:0] status, input integer length);
        integer index;
        begin
            wait_ready();
            for (index=0; index<40; index=index+1) tx[index]=0;
            exchange_window(40,0);
            check_response(status,length);
            check(host_ready===0, "exact fetch consumes pending response");
        end
    endtask

    task transact(input [7:0] command, input [7:0] core,
                  input [15:0] address, input [7:0] count, input integer length,
                  input [7:0] expected_status, input integer response_length);
        integer index;
        begin
            check(host_ready===0, "new command has no unread response");
            make_packet(command,core,address,count,length);
            exchange_window(packet_length,0);
            for (index=0; index<packet_length; index=index+1)
                check(rx[index]===0, "request window returns zeros");
            fetch_response(expected_status,response_length);
        end
    endtask

    task configure(input [7:0] core, input [7:0] owner, input [7:0] open_drain,
                   input [7:0] expected_status);
        begin
            clear_payload(); payload[0]=owner; payload[1]=open_drain;
            transact(8'h30,core,0,0,2,expected_status,0);
        end
    endtask

    task upload_program(input [7:0] core, input integer word_count);
        integer address, chunk, word_index, byte_index;
        reg [15:0] crc;
        begin
            payload_u32(word_count);
            transact(8'h10,core,0,0,4,0,0);
            crc=16'hffff;
            for (address=0; address<word_count; address=address+8) begin
                chunk=(word_count-address>8) ? 8 : word_count-address;
                clear_payload();
                for (word_index=0; word_index<chunk; word_index=word_index+1)
                    for (byte_index=0; byte_index<4; byte_index=byte_index+1) begin
                        payload[4*word_index+byte_index]=program_words[address+word_index][byte_index*8 +: 8];
                        crc=crc_byte(crc,payload[4*word_index+byte_index]);
                    end
                transact(8'h11,core,address,chunk,4*chunk,0,0);
            end
            clear_payload(); payload[0]=crc[7:0]; payload[1]=crc[15:8];
            transact(8'h12,core,0,0,2,0,0);
            image_crc=crc;
            check(dut.program_valid[core]===1'b1, "complete CRC-checked image becomes valid");
        end
    endtask

    task make_toggle_program;
        begin
            program_words[0]=32'h1b010000; // PIN 0,HIGH
            program_words[1]=32'h1900000e; // SLEEP 14
            program_words[2]=32'h1b000000; // PIN 0,LOW
            program_words[3]=32'h1900000e;
            program_words[4]=32'h13000000; // JMP 0
        end
    endtask

    task start_gpio_monitor;
        begin
            monitor_gpio=1; edge_count=0; last_pin=0;
        end
    endtask

    task check_status_history;
        integer index;
        reg [191:0] expected;
        begin
            captured_timestamp={rx[21],rx[20],rx[19],rx[18]};
            expected=status_history[captured_timestamp[15:0]];
            for (index=0; index<24; index=index+1)
                check(rx[index+6]===expected[index*8 +: 8], "STATUS fields captured from one observed edge");
        end
    endtask

    `include "monitor_checks.vh"
    `include "wrap_checks.vh"
    `include "ack_checks.vh"

    initial begin
        #200000000;
        $display("HOST_RTL_FAIL global timeout case=%s",current_case);
        $fatal(1);
    end

    initial begin
        run_monitor_traces();
        check_monitor_controls();
        check_three_records();
        check_timestamp_wrap("monitor_late_before_wrap",32'hffffffff,0);
        check_timestamp_wrap("monitor_late_at_wrap",32'd0,0);
        check_timestamp_wrap("monitor_late_after_wrap",32'd1,0);
        check_timestamp_wrap("monitor_deadline_tie_at_wrap",32'd0,1);
        check_snapshot_ack("core0_fault_before_ack",0,-1);
        check_snapshot_ack("core0_fault_on_ack",0,0);
        check_snapshot_ack("core0_fault_after_ack",0,1);
        check_snapshot_ack("core1_fault_before_ack",1,-1);
        check_snapshot_ack("core1_fault_on_ack",1,0);
        check_snapshot_ack("core1_fault_after_ack",1,1);
        current_case="request_valid_and_response_take_adjacent_cs";
        reset_system();
        // Deliberately violate the CS idle interval. One clock of CS high
        // aliases the next CS assertion with consumption of the link pulse.
        for (i=0;i<32;i=i+1) payload[i]=8'h53+i;
        make_packet(8'h20,1,16'd240,16,32);
        start_window();
        for (i=0;i<packet_length;i=i+1) transfer_byte(tx[i],rx[i]);
        #80; host_cs_n=1; host_mosi=0;
        #10; host_cs_n=0;
        #80;
        for (i=0;i<40;i=i+1) begin
            transfer_byte(8'h00,rx[i]);
            check(rx[i]===0,"one-cycle CS gap cannot expose the new reply");
        end
        end_window();
        check(host_ready===1,"request survived CS handoff");
        start_window();
        for (i=0;i<40;i=i+1) transfer_byte(8'h00,rx[i]);
        check_response(0,0);
        #80; host_cs_n=1; host_mosi=0;
        #10; host_cs_n=0;
        #80;
        for (i=0;i<40;i=i+1) begin
            transfer_byte(8'h00,rx[i]);
            check(rx[i]===0,"one-cycle CS gap cannot replay an already consumed reply");
        end
        end_window();
        check(host_ready===0,"consumed reply remains cleared");
        transact(8'h21,1,240,16,0,0,32);
        for (i=0;i<32;i=i+1) check(rx[6+i]===payload[i],"full write survived CS handoff");
        finish_case();

        current_case="read_payload_staging_replay_and_padding";
        reset_system();
        for (i=0;i<32;i=i+1) payload[i]=8'h95-i;
        transact(8'h20,0,240,16,32,0,0);
        for (k=16;k>=1;k=k-1) begin
            make_packet(8'h21,0,240,k,0);
            exchange_window(packet_length,0);
            wait_ready();
            for (i=0;i<40;i=i+1) tx[i]=0;
            exchange_window(39,0);
            check(host_ready===1,"short fetch retains the full response");
            for (i=0;i<39;i=i+1) saved[i]=rx[i];
            fetch_response(0,2*k);
            for (i=0;i<39;i=i+1) check(rx[i]===saved[i],"read reply replay is immutable");
            for (i=0;i<2*k;i=i+1) check(rx[6+i]===payload[i],"read returned current payload");
        end
        finish_case();

        current_case="reset_info_and_idle_poll";
        reset_system();
        value_crc=16'hffff;
        value_crc=crc_byte(value_crc,"1"); value_crc=crc_byte(value_crc,"2");
        value_crc=crc_byte(value_crc,"3"); value_crc=crc_byte(value_crc,"4");
        value_crc=crc_byte(value_crc,"5"); value_crc=crc_byte(value_crc,"6");
        value_crc=crc_byte(value_crc,"7"); value_crc=crc_byte(value_crc,"8");
        value_crc=crc_byte(value_crc,"9");
        check(value_crc===16'h4b37,"independent CRC known answer 123456789");
        for (i=0;i<40;i=i+1) tx[i]=0;
        exchange_window(40,0);
        for (i=0;i<40;i=i+1) check(rx[i]===0,"idle fetch returns zero");
        check(host_ready===0,"idle poll does not create response");
        transact(0,8'hff,0,0,0,0,16);
        check({rx[13],rx[12],rx[11],rx[10],rx[9],rx[8],rx[7],rx[6]}===64'h1008020204200201,"INFO geometry literal");
        check({rx[17],rx[16],rx[15],rx[14]}===32'd256,"INFO program capacity");
        check({rx[21],rx[20],rx[19],rx[18]}===32'd256,"INFO data capacity");
        transact(1,0,0,0,0,0,24); check_status_history();
        transact(8'h40,1,0,0,0,0,12);
        for (i=6;i<18;i=i+1) check(rx[i]===0,"empty snapshot is all zeros");
        transact(8'h42,1,0,0,0,0,14);
        for (i=6;i<20;i=i+1) check(rx[i]===0,"empty extended snapshot is all zeros");
        finish_case();

        current_case="spi_phase_and_rate_sweeps";
        // INFO above ran 1 ps before a rising clk edge. Repeat 1 ps after
        // it at the same eight-tick CS setup, then vary both phase and rate.
        for (i=0;i<6;i=i+1) begin
            phase_offset=5.001-i; half_period=80+7*i;
            transact(0,8'hff,0,0,0,0,16);
        end
        phase_offset=3.001; half_period=80;
        finish_case();

        current_case="empty_partial_and_truncated_frames";
        exchange_window(0,0); packet_sequence=255; fetch_response(1,0);
        exchange_window(0,3); packet_sequence=255; fetch_response(1,0);
        make_packet(0,8'hff,0,0,0);
        exchange_window(2,0); packet_sequence=255; fetch_response(1,0);
        make_packet(0,8'hff,0,0,0);
        exchange_window(packet_length-1,0); fetch_response(1,0);
        make_packet(0,8'hff,0,0,0);
        exchange_window(packet_length,1); fetch_response(1,0);
        check(dut.program_valid===0 && dut.owner_mask===0,"malformed windows have no core effects");
        finish_case();

        current_case="frame_crc_header_and_overflow_rejection";
        make_packet(0,8'hff,0,0,0); tx[packet_length-1]=tx[packet_length-1]^8'h80;
        exchange_window(packet_length,0); fetch_response(2,0);
        make_packet(0,8'hff,0,0,0); tx[0]=8'h12;
        exchange_window(packet_length,0); fetch_response(1,0);
        make_packet(0,8'hff,0,0,0); tx[1]=2;
        exchange_window(packet_length,0); fetch_response(1,0);
        make_packet(0,8'hff,0,0,0); tx[8]=33;
        exchange_window(packet_length,0); fetch_response(1,0);
        make_packet(0,8'hff,0,0,0); tx[packet_length]=0;
        exchange_window(packet_length+1,0); fetch_response(1,0);
        make_packet(0,8'hff,0,0,0);
        for (i=packet_length;i<300;i=i+1) tx[i]=i;
        exchange_window(300,0); fetch_response(1,0);
        check(dut.program_valid===0 && dut.owner_mask===0,"overlong frames cannot alias into valid request");
        clear_payload(); payload[0]=8'h04;
        make_packet(8'h30,0,0,0,2);
        start_window();
        for (i=0;i<packet_length;i=i+1) transfer_byte(tx[i],rx[i]);
        repeat (160) @(negedge clk);
        check(host_ready===0 && dut.owner_mask===0,"even a complete valid packet has no effect before CS rises");
        end_window(); fetch_response(0,0);
        check(dut.owner_mask[7:0]===8'h04,"valid command takes effect after transaction boundary");
        configure(0,0,0,0);
        finish_case();

        current_case="pending_response_short_long_partial_replay";
        make_packet(0,8'hff,0,0,0); exchange_window(packet_length,0); wait_ready();
        for (i=0;i<41;i=i+1) tx[i]=0;
        exchange_window(12,0);
        for (i=0;i<12;i=i+1) saved[i]=rx[i];
        check(host_ready===1,"short response read retains pending response");
        exchange_window(40,1); check_response(0,16);
        for (i=0;i<12;i=i+1) check(rx[i]===saved[i],"partial fetch replays same prefix");
        for (i=0;i<40;i=i+1) saved[i]=rx[i];
        check(host_ready===1,"partial extra response bit retains response");
        exchange_window(41,0); check_response(0,16);
        check(rx[40]===0 && host_ready===1,"overlong fetch pads zero and retains response");
        exchange_window(40,0); check_response(0,16);
        for (i=0;i<40;i=i+1) check(rx[i]===saved[i],"full response replay is immutable");
        check(host_ready===0,"only exact fetch consumes response");
        finish_case();

        current_case="pending_wrong_marker_and_request_are_ignored";
        make_packet(0,8'hff,0,0,0); exchange_window(packet_length,0); wait_ready();
        j=packet_sequence;
        clear_payload(); payload[0]=8'h55;
        make_packet(8'h30,0,0,0,2); exchange_window(packet_length,0);
        for (i=0;i<packet_length;i=i+1) check(rx[i]===0,"new request while READY returns zeros");
        check(host_ready===1 && dut.owner_mask===0,"pending response blocks state-changing request");
        for (i=0;i<40;i=i+1) tx[i]=0;
        tx[0]=1; exchange_window(40,0);
        for (i=0;i<40;i=i+1) check(rx[i]===0,"nonzero fetch marker returns zeros");
        check(host_ready===1,"wrong marker does not consume response");
        packet_sequence=j; fetch_response(0,16);
        finish_case();

        current_case="command_core_field_and_count_rejections";
        clear_payload();
        transact(8'hfe,2,0,0,0,3,0);
        transact(0,0,0,0,0,4,0);
        transact(1,2,0,0,0,4,0);
        transact(1,8'hff,0,0,0,4,0);
        transact(0,8'hff,1,0,0,5,0);
        transact(1,0,0,1,0,5,0);
        transact(8'h32,0,0,0,1,5,0);
        transact(8'h42,8'hff,0,0,0,4,0);
        transact(8'h42,0,1,0,0,5,0);
        transact(8'h42,0,0,1,0,5,0);
        transact(8'h42,1,0,0,1,5,0);
        transact(8'h20,0,0,0,0,8,0);
        transact(8'h21,0,0,17,0,8,0);
        transact(8'h11,0,0,9,0,8,0);
        payload_u32(0); transact(8'h10,0,0,0,4,8,0);
        payload_u32(257); transact(8'h10,0,0,0,4,8,0);
        clear_payload(); transact(8'h11,0,0,1,4,9,0);
        transact(8'h12,0,0,0,2,9,0);
        transact(8'h31,0,0,0,0,13,0);
        finish_case();

        current_case="upload_order_length_crc_and_validity";
        reset_system();
        payload_u32(3); transact(8'h10,0,0,0,4,0,0);
        check(dut.upload_active[0] && !dut.program_valid[0],"BEGIN invalidates image");
        transact(8'h13,0,0,0,0,0,10);
        check({rx[9],rx[8],rx[7],rx[6]}===32'd3 && {rx[13],rx[12],rx[11],rx[10]}===0,"upload expected/count status");
        check({rx[15],rx[14]}===16'hffff,"new upload CRC seed");
        clear_payload(); transact(8'h12,0,0,0,2,11,0);
        payload_u32(32'h02001234);
        transact(8'h11,0,1,1,4,10,0);
        transact(8'h11,0,0,1,3,5,0);
        transact(8'h11,0,0,4,16,7,0);
        transact(8'h11,0,0,1,4,0,0);
        transact(8'h11,0,0,1,4,10,0);
        clear_payload(); payload[3]=8'h05; payload[0]=1;
        payload[7]=1;
        transact(8'h11,0,1,2,8,0,0);
        transact(8'h13,0,0,0,0,0,10);
        check({rx[13],rx[12],rx[11],rx[10]}===32'd3,"accepted cursor advances only by complete writes");
        image_crc={rx[15],rx[14]};
        value_crc=16'hffff;
        value_crc=crc_byte(value_crc,8'h34); value_crc=crc_byte(value_crc,8'h12);
        value_crc=crc_byte(value_crc,0); value_crc=crc_byte(value_crc,2);
        value_crc=crc_byte(value_crc,1); value_crc=crc_byte(value_crc,0);
        value_crc=crc_byte(value_crc,0); value_crc=crc_byte(value_crc,5);
        value_crc=crc_byte(value_crc,0); value_crc=crc_byte(value_crc,0);
        value_crc=crc_byte(value_crc,0); value_crc=crc_byte(value_crc,1);
        check(image_crc===value_crc,"rolling image CRC matches independent bytes");
        clear_payload(); payload[0]=image_crc[7:0]^1; payload[1]=image_crc[15:8];
        transact(8'h12,0,0,0,2,12,0);
        transact(8'h31,0,0,0,0,13,0);
        check(!dut.program_valid[0],"failed image CRC leaves image invalid");
        payload[0]=image_crc[7:0]; transact(8'h12,0,0,0,2,0,0);
        transact(8'h13,0,0,0,0,0,10);
        for (i=6;i<14;i=i+1) check(rx[i]===0,"committed upload status is inactive");
        check({rx[15],rx[14]}===16'hffff,"inactive upload CRC sentinel");
        transact(8'h31,0,0,0,0,0,0);
        check(!dut.running[0] && dut.registers[15:0]===16'h1235,"uploaded instructions execute through SRAM");
        payload_u32(1); transact(8'h10,0,0,0,4,0,0);
        check(!dut.program_valid[0] && dut.loaded_words[8:0]===0,"replacement BEGIN drops old image validity");
        finish_case();

        current_case="maximum_image_and_address_boundaries";
        reset_system();
        for (i=0;i<256;i=i+1) program_words[i]=0;
        program_words[255]=32'h01000000;
        upload_program(0,256);
        check(dut.loaded_words[8:0]===9'd256,"256-word image length does not wrap");
        transact(8'h31,0,256,0,0,7,0);
        transact(8'h31,0,16'hffff,0,0,7,0);
        transact(8'h31,0,255,0,0,0,0);
        check(!dut.running[0] && dut.pc[16:0]===17'd255,"last valid instruction executes");
        finish_case();

        current_case="data_chunks_bounds_and_no_partial_writes";
        reset_system();
        for (i=0;i<16;i=i+1) begin payload[2*i]=i; payload[2*i+1]=8'ha0+i; end
        transact(8'h20,0,240,16,32,0,0);
        transact(8'h21,0,240,16,0,0,32);
        for (i=0;i<16;i=i+1)
            check({rx[7+2*i],rx[6+2*i]}==={8'ha0+i[7:0],i[7:0]},"16-word data readback and byte order");
        payload_u32(32'hfeedbeef);
        transact(8'h20,0,255,2,4,7,0);
        transact(8'h20,0,16'hffff,2,4,7,0);
        transact(8'h21,0,256,1,0,7,0);
        transact(8'h21,0,16'hffff,1,0,7,0);
        make_packet(8'h20,0,240,2,4); tx[packet_length-1]=tx[packet_length-1]^1;
        exchange_window(packet_length,0); fetch_response(2,0);
        make_packet(8'h20,0,240,2,4); exchange_window(packet_length,3); fetch_response(1,0);
        transact(8'h21,0,240,16,0,0,32);
        for (i=0;i<16;i=i+1)
            check({rx[7+2*i],rx[6+2*i]}==={8'ha0+i[7:0],i[7:0]},"rejected data spans leave every word intact");
        payload_u32(16'h55aa); transact(8'h20,1,255,1,2,0,0);
        transact(8'h21,1,255,1,0,0,2);
        check({rx[7],rx[6]}===16'h55aa,"peer RAM write reaches private bank");
        transact(8'h21,0,255,1,0,0,2);
        check({rx[7],rx[6]}===16'haf0f,"peer write leaves first bank unchanged");
        finish_case();

        current_case="ownership_open_drain_and_atomic_dual_start";
        reset_system();
        configure(0,1,1,0);
        configure(1,1,0,14);
        configure(1,2,4,5);
        configure(1,2,2,0);
        check(dut.owner_mask===16'h0201 && dut.open_drain_mask===16'h0201,"disjoint masks and open-drain subset");
        program_words[0]=32'h1b000000; program_words[1]=32'h13000001;
        upload_program(0,2);
        before_starts0=start_count0; before_starts1=start_count1;
        clear_payload(); transact(8'h33,8'hff,0,0,4,13,0);
        check(start_count0==before_starts0 && start_count1==before_starts1,"unloaded peer prevents either start");
        program_words[0]=32'h1b100000; upload_program(1,2);
        clear_payload(); payload[2]=2; transact(8'h33,8'hff,0,0,4,7,0);
        check(start_count0==before_starts0 && start_count1==before_starts1,"invalid peer entry starts neither core");
        clear_payload(); dual_start_expected=1;
        transact(8'h33,8'hff,0,0,4,0,0);
        check(!dual_start_expected && dut.running===3,"atomic dual start observed");
        check(pins_oe===3 && pins_out===0,"both open-drain owners drive only low");
        transact(8'h32,0,0,0,0,0,0);
        check(pins_oe===2 && dut.running===2,"STOP releases only selected core pins");
        transact(8'h32,1,0,0,0,0,0);
        program_words[0]=32'h1b010000; program_words[1]=32'h01000000;
        upload_program(0,2); transact(8'h31,0,0,0,0,0,0);
        check(pins_oe===0 && dut.snapshot_cause[3:0]===5,"active-high open-drain operation faults and releases outputs");
        finish_case();

        current_case="live_status_snapshot_and_independent_ack";
        reset_system();
        program_words[0]=32'h16000000; program_words[1]=32'h13000001;
        upload_program(0,2); upload_program(1,2);
        clear_payload(); transact(8'h33,8'hff,0,0,4,0,0);
        check(dut.snapshot_valid===3,"both cores capture independent timeout records");
        transact(8'h40,0,0,0,0,0,12);
        check(rx[6]===1 && rx[7]===1 && rx[8]===0 && rx[9]===8'hff,"snapshot source/cause/pins payload");
        check({rx[13],rx[12],rx[11],rx[10]}===0,"snapshot faulting PC");
        captured_timestamp={rx[17],rx[16],rx[15],rx[14]};
        check(captured_timestamp===dut.snapshot_timestamp[31:0],"snapshot timestamp matches captured shared counter");
        transact(8'h41,0,0,0,0,0,0);
        check(dut.snapshot_valid===2 && dut.running===3,"ACK clears one record without stopping execution");
        transact(8'h40,0,0,0,0,0,12);
        for (i=6;i<18;i=i+1) check(rx[i]===0,"acknowledged record returns zero payload");
        transact(8'h40,1,0,0,0,0,12);
        check(rx[6]===1 && rx[7]===1 && rx[8]===1,"peer record survives selected ACK");
        transact(1,0,0,0,0,0,24); check_status_history();
        transact(8'h32,0,0,0,0,0,0); transact(8'h32,1,0,0,0,0,0);
        finish_case();

        current_case="live_response_is_coherent_and_frozen";
        reset_system(); configure(0,1,0,0); make_toggle_program(); upload_program(0,5);
        start_gpio_monitor(); transact(8'h31,0,0,0,0,0,0);
        make_packet(1,0,0,0,0); exchange_window(packet_length,0); wait_ready();
        for (i=0;i<41;i=i+1) tx[i]=0;
        exchange_window(41,0); check_response(0,24); check_status_history();
        for (i=0;i<40;i=i+1) saved[i]=rx[i];
        repeat (211) @(negedge clk);
        exchange_window(40,0); check_response(0,24);
        for (i=0;i<40;i=i+1) check(rx[i]===saved[i],"live STATUS remains frozen across delayed replay");
        check(edge_count>100,"core advances during response transfer and replay");
        monitor_gpio=0; transact(8'h32,0,0,0,0,0,0);
        finish_case();

        current_case="running_target_rejection_and_peer_upload_isolation";
        reset_system(); configure(0,1,0,0); make_toggle_program(); upload_program(0,5);
        start_gpio_monitor(); transact(8'h31,0,0,0,0,0,0);
        payload_u32(1); transact(8'h10,0,0,0,4,6,0);
        transact(8'h20,0,0,1,2,6,0); transact(8'h21,0,0,1,0,6,0);
        transact(8'h11,0,0,1,4,6,0); transact(8'h12,0,0,0,2,6,0);
        transact(8'h31,0,0,0,0,6,0); configure(0,1,0,6);
        program_words[0]=32'h0200abcd; program_words[1]=32'h01000000;
        upload_program(1,2); transact(8'h31,1,0,0,0,0,0);
        check(dut.registers[143:128]===16'habcd,"peer uploaded program executes correctly");
        payload_u32(16'h9876); transact(8'h20,1,0,1,2,0,0);
        transact(8'h21,1,0,1,0,0,2); check({rx[7],rx[6]}===16'h9876,"peer host data remains accessible");
        transact(8'h41,0,0,0,0,0,0);
        check(edge_count>1000 && dut.running[0],"serial commands leave peer pin schedule uninterrupted");
        monitor_gpio=0; transact(8'h32,0,0,0,0,0,0);
        finish_case();

        current_case="response_created_during_busy_window_is_not_consumed";
        reset_system();
        make_packet(0,8'hff,0,0,0); exchange_window(packet_length,0);
        check(host_ready===0,"request remains processing before immediate poll");
        for (i=0;i<40;i=i+1) tx[i]=0;
        exchange_window(40,0);
        for (i=0;i<40;i=i+1) check(rx[i]===0,"busy-at-assertion transaction never exposes later response");
        check(host_ready===1,"response appearing during busy window remains available");
        fetch_response(0,16);
        finish_case();

        current_case="reset_during_partial_request_and_pending_response";
        reset_system(); clear_payload(); payload[0]=8'h7f;
        make_packet(8'h30,0,0,0,2);
        start_window();
        for (i=0;i<8;i=i+1) transfer_byte(tx[i],rx[i]);
        rst_n=0; #31;
        check(pins_oe===0 && host_ready===0,"reset aborts partial serial request");
        host_cs_n=1; host_sck=0; rst_n=1;
        repeat (12) @(negedge clk);
        check(dut.owner_mask===0,"partial pre-reset configuration has no effect");
        make_packet(0,8'hff,0,0,0); exchange_window(packet_length,0); wait_ready();
        rst_n=0; #21; check(host_ready===0,"reset discards pending response");
        rst_n=1; repeat (12) @(negedge clk);
        for (i=0;i<40;i=i+1) tx[i]=0;
        exchange_window(40,0); check(host_ready===0,"old response cannot replay after reset");
        make_packet(0,8'hff,0,0,0); exchange_window(packet_length,0); wait_ready();
        start_window();
        for (i=0;i<5;i=i+1) transfer_byte(0,rx[i]);
        rst_n=0; #21;
        check(host_ready===0 && host_miso===0,"reset aborts an in-progress response transfer");
        host_cs_n=1; host_sck=0; rst_n=1;
        repeat (12) @(negedge clk);
        for (i=0;i<40;i=i+1) tx[i]=0;
        exchange_window(40,0);
        for (i=0;i<40;i=i+1) check(rx[i]===0,"aborted response bytes cannot leak after reset");
        check(host_ready===0,"aborted fetch cannot regenerate a response");
        transact(0,8'hff,0,0,0,0,16);
        finish_case();

        current_case="reset_during_request_processing_discards_side_effects";
        reset_system(); payload_u32(1); make_packet(8'h10,0,0,0,4);
        exchange_window(packet_length,0);
        rst_n=0; #21; rst_n=1; repeat (12) @(negedge clk);
        repeat (150) @(negedge clk);
        check(host_ready===0 && dut.upload_active===0 && dut.program_valid===0,"reset cancels in-flight request and upload metadata");
        transact(8'h13,0,0,0,0,0,10);
        for (i=6;i<14;i=i+1) check(rx[i]===0,"no stale upload after processing reset");
        finish_case();

        current_case="disable_safely_releases_and_requires_reload";
        reset_system(); configure(0,1,0,0);
        program_words[0]=32'h1b010000; program_words[1]=32'h13000001;
        upload_program(0,2); transact(8'h31,0,0,0,0,0,0);
        check(pins_oe===1 && pins_out===1,"core drives before disable");
        #2; ena=0; #1;
        check(pins_oe===0 && host_ready===0,"disable immediately releases externally visible outputs");
        #31; ena=1; repeat (12) @(negedge clk);
        check(dut.running===0 && dut.program_valid===0 && dut.owner_mask===0,"re-enable starts with reset state");
        transact(8'h31,0,0,0,0,13,0);
        finish_case();

        current_case="serial_loaded_bit_count_with_concurrent_gpio";
        reset_system(); configure(0,1,0,0); make_toggle_program(); upload_program(0,5);
        // Literal encoding of firmware/examples/bit_count.asm.
        program_words[0]=32'h02000000; program_words[1]=32'h02100000;
        program_words[2]=32'h0e210000; program_words[3]=32'h1420000f;
        program_words[4]=32'h05100001; program_words[5]=32'h0e310000;
        program_words[6]=32'h02400008; program_words[7]=32'h03530000;
        program_words[8]=32'h08500001; program_words[9]=32'h04050000;
        program_words[10]=32'h0d300001; program_words[11]=32'h0540ffff;
        program_words[12]=32'h15400007; program_words[13]=32'h0520ffff;
        program_words[14]=32'h15200004; program_words[15]=32'h026000ff;
        program_words[16]=32'h0f060000; program_words[17]=32'h01000000;
        upload_program(1,18);
        clear_payload(); payload[0]=8;
        payload[2]=8'h00; payload[4]=8'hff; payload[6]=8'ha5; payload[8]=8'h81;
        payload[10]=8'h3c; payload[12]=8'h7e; payload[14]=8'h10; payload[16]=8'h55;
        transact(8'h20,1,0,9,18,0,0);
        clear_payload(); dual_start_expected=1; start_gpio_monitor();
        transact(8'h33,8'hff,0,0,4,0,0);
        check(!dual_start_expected && dut.running===1,"bit counter finishes while GPIO engine continues");
        check(edge_count>100 && dut.snapshot_valid===0,"GPIO loop advances without a core fault");
        transact(8'h21,1,255,1,0,0,2);
        check({rx[7],rx[6]}===16'd29,"eight input bytes contain 29 set bits");
        check(dut.registers[143:128]===16'd29,"bit count in R0 and SRAM agree");
        monitor_gpio=0; transact(8'h32,0,0,0,0,0,0);
        finish_case();

        current_case="mailbox_directional_counts_errors_and_clear";
        reset_system();
        transact(8'h50,8'hff,0,0,0,0,2);
        check({rx[7],rx[6]}===16'h0000,"reset empties both mailboxes");
        // A receive on the first send edge observes the old empty FIFO.
        program_words[0]=32'h1e000000; // RECV R0,0
        program_words[1]=32'h01000000;
        upload_program(0,2);
        program_words[0]=32'h1d000000; // SEND R0,0
        program_words[1]=32'h1d000000;
        program_words[2]=32'h1d000001; // SEND R0,1 times out on full
        program_words[3]=32'h01000000;
        upload_program(1,4);
        clear_payload(); transact(8'h33,8'hff,0,0,4,0,0);
        transact(8'h50,0,0,0,0,4,0);
        transact(8'h50,8'hff,0,1,0,5,0);
        transact(8'h51,1,0,0,0,4,0);
        transact(8'h51,8'hff,1,0,0,5,0);
        transact(8'h51,8'hff,0,0,1,5,0);
        make_packet(8'h51,8'hff,0,0,0);
        tx[packet_length-1]=tx[packet_length-1]^1;
        exchange_window(packet_length,0); fetch_response(2,0);
        transact(8'h50,8'hff,0,0,0,0,2);
        check(rx[6]===0 && rx[7]===2,"invalid clears retain both words from core 1");
        transact(8'h42,0,0,0,0,0,14);
        check(rx[6]===1 && rx[7]===9 && rx[18]===0 && rx[19]===0,
              "empty receive observed zero counts before the peer's same-edge send");
        transact(8'h51,8'hff,0,0,0,0,0);
        transact(8'h50,8'hff,0,0,0,0,2);
        check({rx[7],rx[6]}===0,"valid stopped clear empties the FIFOs");
        transact(8'h40,0,0,0,0,0,12);
        check(rx[6]===1 && rx[7]===9 && rx[8]===0 && rx[10]===0,"empty timeout record survives clear");
        captured_timestamp={rx[17],rx[16],rx[15],rx[14]};
        transact(8'h40,1,0,0,0,0,12);
        check(rx[6]===1 && rx[7]===8 && rx[8]===1 && rx[10]===2,"full timeout record survives clear");
        check({rx[17],rx[16],rx[15],rx[14]}===captured_timestamp+32'd5,"faults separated by five ticks");
        for (i=6;i<18;i=i+1) saved[i]=rx[i];
        transact(8'h42,1,0,0,0,0,14);
        for (i=6;i<18;i=i+1) check(rx[i]===saved[i],"legacy and extended snapshot prefixes agree");
        check(rx[18]===0 && rx[19]===2,"core 1 remembers its full FIFO after both queues were cleared");
        finish_case();

        current_case="mailbox_live_replay_and_stopped_only_clear";
        reset_system(); pins_in=0;
        program_words[0]=32'h1d000000; // SEND R0,0
        program_words[1]=32'h1601ffff; // WAIT 0,HIGH,65535
        program_words[2]=32'h1d000000; // SEND R0,0
        program_words[3]=32'h13000003; // JMP 3
        upload_program(0,4);
        program_words[0]=32'h1d000000;
        program_words[1]=32'h01000000;
        upload_program(1,2);
        clear_payload(); transact(8'h33,8'hff,0,0,4,0,0);
        transact(8'h51,8'hff,0,0,0,6,0);
        make_packet(8'h50,8'hff,0,0,0);
        exchange_window(packet_length,0); wait_ready();
        for (i=0;i<40;i=i+1) tx[i]=0;
        exchange_window(8,0);
        check(host_ready===1 && rx[6]===1 && rx[7]===1,"both directions reported in short fetch");
        pins_in=1;
        repeat (16) @(negedge clk);
        fetch_response(0,2);
        check(rx[6]===1 && rx[7]===1,"replay is frozen across second send");
        transact(8'h50,8'hff,0,0,0,0,2);
        check(rx[6]===2 && rx[7]===1,"fresh count reports live queues in sender order");
        transact(8'h32,0,0,0,0,0,0);
        transact(8'h50,8'hff,0,0,0,0,2);
        check(rx[6]===2 && rx[7]===1,"STOP preserves pending words");
        transact(8'h51,8'hff,0,0,0,0,0);
        transact(8'h50,8'hff,0,0,0,0,2);
        check({rx[7],rx[6]}===0,"stopped clear discards both directions");
        finish_case();

        current_case="asynchronous_reset_release_and_gpio_sampling";
        reset_system();
        check_release_and_gpio(0,4.999);
        check_release_and_gpio(0,5.001);
        check_release_and_gpio(1,4.999);
        check_release_and_gpio(1,5.001);
        finish_case();

        current_case="simultaneous_snapshot_counts_and_replay";
        reset_system(); pins_in=0;
        // Two sends by core 0 and one by core 1 leave the queues at [2,1].
        // Both cores then time out at PC 2 on the same edge.
        program_words[0]=32'h1d000000;
        program_words[1]=32'h1d000000;
        program_words[2]=32'h1d000000; // SEND R0,0 on full
        program_words[3]=32'h1601ffff; // WAIT 0,HIGH,65535
        program_words[4]=32'h1a000000; // ACK
        program_words[5]=32'h1e000000; // drain the peer FIFO
        program_words[6]=32'h1e000000; // RECV R0,0 on empty
        program_words[7]=32'h13000007;
        upload_program(0,8);
        program_words[0]=32'h1d000000;
        program_words[1]=32'h00000000; // NOP
        program_words[2]=32'h16010000; // WAIT 0,HIGH,0 on low
        program_words[3]=32'h01000000;
        upload_program(1,4);
        clear_payload(); transact(8'h33,8'hff,0,0,4,0,0);
        make_packet(8'h42,0,0,0,0); exchange_window(packet_length,0); wait_ready();
        for (i=0;i<40;i=i+1) tx[i]=0;
        exchange_window(20,0);
        check(host_ready===1 && rx[6]===1 && rx[7]===8 && rx[8]===0 && rx[10]===2,
              "short read sees the first core's full timeout");
        check(rx[18]===2 && rx[19]===1,"short read includes both failure counts");
        captured_timestamp={rx[17],rx[16],rx[15],rx[14]};
        for (i=0;i<20;i=i+1) saved[i]=rx[i];
        // Allow firmware to replace the record while a response is pending.
        pins_in=1;
        repeat (32) @(negedge clk);
        fetch_response(0,14);
        for (i=0;i<20;i=i+1) check(rx[i]===saved[i],"replay survives firmware ACK and recapture");
        transact(8'h50,8'hff,0,0,0,0,2);
        check(rx[6]===2 && rx[7]===0,"queue drained after GPIO release");
        transact(8'h42,0,0,0,0,0,14);
        check(rx[6]===1 && rx[7]===9 && rx[8]===0 && rx[9]===1 && rx[10]===6,
              "new read sees the replacement empty timeout");
        check(rx[18]===2 && rx[19]===0,"new first failure captures the drained queue");
        transact(8'h41,0,0,0,0,0,0);
        transact(8'h42,0,0,0,0,0,14);
        for (i=6;i<20;i=i+1) check(rx[i]===0,"host ACK clears the selected extended record");
        transact(8'h42,1,0,0,0,0,14);
        check(rx[6]===1 && rx[7]===1 && rx[8]===1 && rx[9]===0 && rx[10]===2,
              "peer keeps its original pin timeout across both ACKs");
        check({rx[17],rx[16],rx[15],rx[14]}===captured_timestamp,"simultaneous failures share timestamp");
        check(rx[18]===2 && rx[19]===1,"peer kept the original counts in sender order");
        finish_case();

        $display("HOST_RTL_PASS cases=%0d checks=%0d",cases,checks);
        $finish;
    end
endmodule

`default_nettype wire
