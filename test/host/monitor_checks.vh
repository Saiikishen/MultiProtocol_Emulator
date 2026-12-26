// SPDX-License-Identifier: Apache-2.0
// Included by tb_host.v. All settings, arm operations and final record
// reads cross the SPI link. Internal signals below are read-only probes.
task run_monitor_traces;
    string path, name;
    integer fd, total, number, n, length, index, b;
    time zero_edge;
    reg [31:0] stamp;
    reg [95:0] cfg;
    reg [7:0] idle;
    reg [63:0] raw, meta, sync;
    reg [191:0] expected;
    reg [108:0] retained;
    begin
        if (!$value$plusargs("TRACES=%s", path) ||
            !$value$plusargs("NTRACES=%d", total) || total<=0)
            $fatal(1, "HOST_RTL_FAIL missing monitor traces or count");
        fd = $fopen(path,"r");
        if (!fd) $fatal(1, "HOST_RTL_FAIL cannot open traces");
        for (number=0; number<total; number=number+1) begin
            n = $fscanf(fd,"%s %h %h %d",name,cfg,idle,length);
            if (n!=4 || length<1 || length>100000 || ^{cfg,idle,length}===1'bx)
                $fatal(1, "HOST_RTL_FAIL invalid trace header %0d",number);
            current_case = {"monitor_",name};
            @(negedge clk);
            rst_n=0; pins_in=idle;
            repeat (3) @(negedge clk);
            rst_n=1;
            repeat (2) @(negedge clk);
            // First active rising edge follows this falling edge. Count
            // time independently from the DUT's 32-bit timestamp counter.
            zero_edge=$time;
            clear_payload();
            for (b=0; b<12; b=b+1) payload[b]=cfg[8*b +: 8];
            transact(8'h60,8'hff,0,0,12,0,0);
            payload[0]=1;
            transact(8'h61,8'hff,0,0,1,0,0);
            expected=0;
            expected[184 +: 8]=3;
            retained=0;
            meta={idle,56'd0};
            sync=meta;
            @(negedge clk);
            for (index=0; index<length+2; index=index+1) begin
                if (index<length) begin
                    n=$fscanf(fd,"%h",raw);
                    if (n!=1 || ^raw===1'bx)
                        $fatal(1, "HOST_RTL_FAIL malformed monitor sample %0d",index);
                end else raw={pins_in,56'd0};
                stamp=($time-zero_edge)/10;
                // Launch at the falling edge or 1 ps before the next rise.
                // Both schedules share the same first sampling edge.
                if (number%2) #4.999;
                pins_in=raw[63:56];
                @(negedge clk);
                check(dut.timestamp===stamp+32'd1,"timestamp origin");
                if ({dut.monitor_hits,dut.monitor_width,dut.monitor_window}!==sync[55:19])
                    $display("raw_index=%0d stamp=%0d expected=%h live=%h",index-2,stamp,
                             sync[55:19],{dut.monitor_hits,dut.monitor_width,dut.monitor_window});
                check({dut.monitor_hits,dut.monitor_width,dut.monitor_window}===sync[55:19],
                      "synchronized decision");
                if (!expected[0] && |sync[55:53]) begin
                    expected[0]=1;
                    expected[8 +: 2]=sync[1:0];
                    expected[16 +: 3]=sync[55:53];
                    expected[24 +: 8]=sync[63:56];
                    expected[32 +: 17]=sync[18:2];
                    expected[64 +: 32]=stamp;
                    // These synthetic trials leave both cores in reset state.
                    retained={1'b1,sync[1:0],sync[55:53],sync[18:2],stamp,sync[63:56],46'd0};
                end
                check({dut.record_valid,dut.record_rule,dut.record_hits,dut.record_interval,
                       dut.record_timestamp,dut.record_pins,dut.record_pc,dut.record_phase,
                       dut.record_running,dut.record_mailbox_counts}===retained,
                      "retained decision and context on the deciding edge");
                sync=meta;
                meta=raw;
            end
            transact(8'h62,8'hff,0,0,0,0,24);
            for (b=0; b<24; b=b+1)
                check(rx[6+b]===expected[8*b +: 8],"monitor SPI record and live flags");
            finish_case();
        end
        if ($fscanf(fd,"%s",name)==1) $fatal(1,"HOST_RTL_FAIL extra monitor traces");
        $fclose(fd);
    end
endtask

task check_monitor_controls;
    integer b;
    reg [91:0] prior_config;
    begin
        current_case="monitor_validation_and_frozen_read";
        reset_system();
        pins_in=1;
        payload[0]=1;
        transact(8'h61,8'hff,0,0,1,5,0); // no configuration
        transact(8'h62,0,0,0,0,4,0);
        transact(8'h63,8'hff,0,1,0,5,0);
        transact(8'h62,8'hff,0,0,0,0,24);
        for (b=6;b<30;b=b+1) check(rx[b]===0,"reset monitor status");

        // A falls, B rises. Enable WIDTH, legal for 3 to 6 ticks.
        clear_payload();
        payload[0]=8'h88; payload[1]=1; payload[2]=3; payload[4]=6;
        transact(8'h60,8'hff,0,0,12,0,0);
        prior_config=dut.monitor_config;
        transact(8'h60,8'hff,0,0,11,5,0);
        transact(8'h60,8'hff,1,0,12,5,0);
        payload[0]=8'h80; transact(8'h60,8'hff,0,0,12,5,0); // same pin
        payload[0]=8'hc8; payload[1]=9;
        transact(8'h60,8'hff,0,0,12,5,0); // I2C with rising SCL
        payload[0]=8'h88; payload[1]=0; transact(8'h60,8'hff,0,0,12,5,0);
        payload[1]=8'h81; transact(8'h60,8'hff,0,0,12,5,0);
        payload[1]=1; payload[2]=7; transact(8'h60,8'hff,0,0,12,5,0);
        payload[2]=3; payload[6]=1; transact(8'h60,8'hff,0,0,12,5,0);
        payload[6]=0; payload[2]=2; make_packet(8'h60,8'hff,0,0,12);
        tx[packet_length-1]=tx[packet_length-1]^1;
        exchange_window(packet_length,0); fetch_response(2,0);
        payload[0]=2; transact(8'h61,8'hff,0,0,1,5,0);
        check(!dut.monitor_armed && dut.monitor_config===prior_config,"rejected settings are atomic");
        payload[0]=1; transact(8'h61,8'hff,0,0,1,0,0);
        payload[0]=8'h88; transact(8'h60,8'hff,0,0,12,5,0);
        check(dut.monitor_armed && dut.monitor_config===prior_config,"armed settings stay frozen");

        // Serialize an empty slot, then trip the rule during an interrupted
        // read. Neither replay nor an invalid ACK may destroy the new record.
        make_packet(8'h62,8'hff,0,0,0);
        exchange_window(packet_length,0); wait_ready();
        for (b=0;b<40;b=b+1) tx[b]=0;
        exchange_window(12,0);
        @(negedge clk); pins_in=0;
        repeat (2) @(negedge clk);
        pins_in=1;
        fetch_response(0,24);
        for (b=6;b<29;b=b+1) check(rx[b]===0,"empty response frozen before hit");
        check(rx[29]===3,"frozen response includes live arm flags");
        transact(8'h63,8'hff,0,0,1,5,0);
        payload[0]=0; transact(8'h61,8'hff,0,0,1,0,0);
        transact(8'h62,8'hff,0,0,0,0,24);
        check(rx[6]===1 && rx[7]===1 && rx[10]===2 && rx[29]===1,"disarm preserves new slot");
        transact(8'h63,8'hff,0,0,0,0,0);
        @(negedge clk); pins_in=0;
        @(negedge clk); pins_in=1;
        transact(8'h62,8'hff,0,0,0,0,24);
        for (b=6;b<29;b=b+1) check(rx[b]===0,"disarmed pulse cannot refill slot");
        payload[0]=1; transact(8'h61,8'hff,0,0,1,0,0);
        @(negedge clk); pins_in=0;
        @(negedge clk); pins_in=1;
        repeat (4) @(negedge clk);
        check(dut.record_valid===1,"armed record before disable");
        ena=0; #1;
        check({dut.record_valid,dut.monitor_armed,dut.monitor_config}===94'd0,
              "asynchronous disable resets monitor and configuration");
        ena=1;
        finish_case();
    end
endtask

task check_three_records;
    reg [31:0] decision;
    integer b;
    begin
        current_case="monitor_running_cores_and_independent_ack";
        reset_system();
        pins_in=1;
        // Both engines keep an earlier failure and wait for pin 7 high.
        program_words[0]=32'h1d000000; // SEND
        program_words[1]=32'h1d000000;
        program_words[2]=32'h1d000000; // MAILBOX_FULL
        program_words[3]=32'h1671ffff;
        program_words[4]=32'h1e000000; // RECV
        program_words[5]=32'h01000000;
        upload_program(0,6);
        program_words[1]=32'h16710000; // WAIT_TIMEOUT
        program_words[2]=32'h1671ffff;
        program_words[3]=32'h1e000000;
        program_words[4]=32'h01000000;
        upload_program(1,5);
        clear_payload(); transact(8'h33,8'hff,0,0,4,0,0);
        payload[0]=8'h88; payload[1]=5; payload[2]=2; payload[4]=2; payload[10]=1;
        transact(8'h60,8'hff,0,0,12,0,0);
        payload[0]=1; transact(8'h61,8'hff,0,0,1,0,0);
        check(dut.running===3 && dut.snapshot_valid===3,"two old records with both engines active");
        @(negedge clk); pins_in=0;
        @(negedge clk); pins_in=8'hd5;
        decision=dut.timestamp+2;
        // WIDTH + MISSING coincide with both WAITs seeing pin 7. Check
        // first that the PCs advance precisely when the monitor captures.
        repeat (3) @(negedge clk);
        check(dut.record_valid===1 && dut.pc==={17'd3,17'd4} && dut.phase==={3'd1,3'd1},
              "cores and monitor consume one synchronized sample");
        transact(8'h62,8'hff,0,0,0,0,24);
        check({rx[9],rx[8],rx[7],rx[6]}===32'hd5050101,"priority and synchronized GPIO");
        check({rx[13],rx[12],rx[11],rx[10]}===1,"one tick WIDTH");
        check({rx[17],rx[16],rx[15],rx[14]}===decision,"monitor decision timestamp");
        check({rx[21],rx[20],rx[19],rx[18]}===3 && {rx[25],rx[24],rx[23],rx[22]}===2,
              "monitor captures both pre-release PCs");
        check({rx[29],rx[28],rx[27],rx[26]}===32'h03060324,"armed, counts 2/1, both running in WAIT");
        check(dut.running===0 && dut.mailbox_counts===1,"both cores drained one word and halted");
        for (b=6;b<30;b=b+1) saved[b]=rx[b];
        transact(8'h41,0,0,0,0,0,0);
        transact(8'h62,8'hff,0,0,0,0,24);
        for (b=6;b<30;b=b+1) check(rx[b]===saved[b],"core 0 ACK cannot clear monitor");

        // Race an ACK against the next WIDTH violation. After CS rises,
        // two sync edges, link publication, accept, framing, nine CRC
        // edges and dispatch put the ACK pulse on sampling edge 16.
        fork
            transact(8'h63,8'hff,0,0,0,0,0);
            begin
                @(posedge host_cs_n);
                repeat (12) @(negedge clk);
                pins_in=0;
                @(negedge clk); pins_in=8'h23;
                decision=dut.timestamp+2;
                repeat (3) @(posedge clk);
                check(dut.monitor_ack===1,"ACK aligned with incoming sample");
                #1;
                check(dut.monitor_hits===1 && dut.record_timestamp===decision,
                      "capture beats simultaneous serial ACK");
            end
        join
        transact(8'h62,8'hff,0,0,0,0,24);
        check({rx[9],rx[8],rx[7],rx[6]}===32'h23010101 &&
              {rx[17],rx[16],rx[15],rx[14]}===decision && rx[26]===0 && rx[27]===0 && rx[28]===1,
              "replacement reports new pins, timestamp and stopped context");
        transact(8'h63,8'hff,0,0,0,0,0);
        check(dut.snapshot_valid===2 && dut.record_valid===0,"monitor ACK preserves core 1");
        transact(8'h42,1,0,0,0,0,14);
        check(rx[6]===1 && rx[7]===1 && rx[10]===1,"peer WAIT timeout survives other ACKs");
        finish_case();
    end
endtask
