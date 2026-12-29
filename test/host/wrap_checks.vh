// SPDX-License-Identifier: Apache-2.0
// Included by tb_host.v. The timestamp is seeded once per trial on an idle
// falling edge. The real 32-bit counter must then advance through zero.
task check_timestamp_wrap(input string name, input [31:0] decision, input tie);
    integer tick, b, core;
    reg [7:0] deadline_pins;
    reg [191:0] expected_monitor;
    reg [111:0] expected_snapshot;
    begin
        current_case=name;
        reset_system();
        pins_in=1;
        // Both programs start their second WAIT two ticks after the
        // synchronized fall of GPIO 0, so both deadlines equal A+2048.
        program_words[0]=32'h1600ffff; // WAIT 0, LOW, 65535
        program_words[1]=32'h161107fe; // WAIT 1, HIGH, 2046
        program_words[2]=32'h01000000; // HALT
        upload_program(0,3);
        program_words[1]=32'h162107fe; // WAIT 2, HIGH, 2046
        upload_program(1,3);
        clear_payload();
        payload[0]=8'h88; // A falls on GPIO 0, B rises on GPIO 1
        payload[1]=4;    // MISSING
        payload[11]=8;   // 2048 ticks
        transact(8'h60,8'hff,0,0,12,0,0);
        payload[0]=1;
        transact(8'h61,8'hff,0,0,1,0,0);
        clear_payload();
        transact(8'h33,8'hff,0,0,4,0,0);
        check(dut.monitor_armed===1 && dut.running===3 && dut.phase===6'h24 && dut.pc===0,
              "armed with both cores waiting on GPIO 0");

        // T=0 denotes the deadline, not necessarily a timestamp of zero.
        // Launch at T-2 for consumption on T through the two input flops.
        deadline_pins=tie ? 8'h02 : 8'h04;
        @(negedge clk);
        dut.timestamp=decision-32'd2050;
        pins_in=0;
        fork
            transact(8'h01,0,0,0,0,0,24); // freeze STATUS before wrap, fetch across it
            begin
                for (tick=-2050;tick<=2;tick=tick+1) begin
                    if (tick==-2) pins_in=deadline_pins;
                    if (tick==-1) pins_in=8'h06; // the other event is one tick late
                    @(negedge clk);
                    check(dut.timestamp===decision+tick+32'd1,"counter advances through wrap");
                    if (tick>=-2)
                        check(host_ready===1 && host_cs_n===0,"STATUS fetch spans the wrap");
                    if (tick<0)
                        check(dut.snapshot_valid===0 && dut.record_valid===0 && dut.monitor_hits===0,
                              "no early timeout or monitor decision");
                    if (tick==-2048)
                        check(dut.pc==={17'd1,17'd1} && dut.phase===6'h09,
                              "synchronized opening releases both cores");
                    if (tick>=-2046 && tick<0)
                        check(dut.pc==={17'd1,17'd1} && dut.phase===6'h24 && dut.wait_result===0,
                              "both deadline waits remain pending");
                    if (tick==0) begin
                        check(dut.pc==={17'd2,17'd2} && dut.phase===6'h09 &&
                              dut.wait_result===(tie ? 4'b1001 : 4'b0110),
                              "one deadline event and one timeout on the same edge");
                        check(dut.snapshot_valid===(tie ? 2'b10 : 2'b01) &&
                              dut.monitor_hits===(tie ? 3'b000 : 3'b100) && dut.record_valid===!tie,
                              "only the missed input times out");
                    end
                    if (tick>0) check(dut.monitor_hits===0,"late edge cannot retrigger monitor");
                end
            end
        join
        check_status_history();
        check(captured_timestamp>=32'hfffff800 && rx[6]===1 && rx[8]===4 && rx[10]===1 &&
              rx[27]===0 && dut.running===0,"pre-wrap STATUS survives resolution and HALT");

        // Check the entire serial payload, including timestamp zero, the
        // pre-resolution WAIT context, empty mailbox counts and live flags.
        expected_monitor=0;
        expected_monitor[191:184]=3;
        if (!tie)
            expected_monitor={32'h03000324,32'd1,32'd1,decision,32'd2048,32'h04040301};
        transact(8'h62,8'hff,0,0,0,0,24);
        for (b=0;b<24;b=b+1)
            check(rx[6+b]===expected_monitor[8*b +: 8],"monitor readback across wrap");
        for (core=0;core<2;core=core+1) begin
            expected_snapshot=0;
            if (core==tie)
                expected_snapshot={16'd0,decision,32'd1,deadline_pins,core[7:0],16'h0101};
            transact(8'h42,core,0,0,0,0,14);
            for (b=0;b<14;b=b+1)
                check(rx[6+b]===expected_snapshot[8*b +: 8],"core readback across wrap");
        end
        finish_case();
    end
endtask
