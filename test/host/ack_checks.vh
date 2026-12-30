// SPDX-License-Identifier: Apache-2.0
// Included by tb_host.v. A real ACK_SNAPSHOT packet meets a SEND timeout.
// delta is the failing SEND edge relative to ACK consumption (-1, 0, +1).
task expect_core_record(input [7:0] core, input [111:0] record);
    integer b;
    begin
        transact(8'h42,core,0,0,0,0,14);
        for (b=0;b<14;b=b+1)
            check(rx[6+b]===record[8*b +: 8],"extended record at ACK boundary");
    end
endtask

task check_snapshot_ack(input string name, input [7:0] target, input integer delta);
    integer core, step, b;
    reg [7:0] peer;
    reg [3:0] counts;
    reg [31:0] first_tick, width_tick, fault_tick;
    reg [191:0] expected_monitor;
    reg [111:0] expected_target;
    begin
        current_case=name;
        reset_system();
        pins_in=1;
        peer=1-target;
        counts=target ? 4'b1001 : 4'b0110;
        for (core=0;core<2;core=core+1) begin
            // Both record WAIT_TIMEOUT at PC 0 with empty queues. Only
            // the ACK target fills its own FIFO before the shared barrier.
            program_words[0]=32'h16710000; // WAIT 7,HIGH,0
            program_words[1]=32'h1d000000; // SEND R0,0
            program_words[2]=(core==target) ? 32'h1d000000 : 32'h00000000;
            program_words[3]=32'h1661ffff; // WAIT 6,HIGH,65535
            program_words[4]=(core==target) ? 32'h1d000000 : 32'h1e000000; // SEND vs RECV
            program_words[5]=32'h01000000; // HALT
            upload_program(core,6);
        end
        clear_payload();
        payload[0]=8'h88; payload[1]=1; payload[2]=2; payload[4]=2; // GPIO 0 low for exactly 2
        transact(8'h60,8'hff,0,0,12,0,0);
        payload[0]=1;
        transact(8'h61,8'hff,0,0,1,0,0);
        clear_payload();
        fork
            transact(8'h33,8'hff,0,0,4,0,0);
            begin
                // Four START_BOTH payload bytes add four CRC ticks to
                // the 16-edge control path. PC 0 executes two ticks later.
                @(posedge host_cs_n);
                first_tick=dut.timestamp+21;
            end
        join

        // Save an unrelated monitor failure while both cores wait. The
        // synchronized rising edge closes the one-tick low pulse.
        @(negedge clk); pins_in=0;
        @(negedge clk); pins_in=1;
        width_tick=dut.timestamp+2;
        expected_monitor={8'h03,4'd0,counts,16'h0324,32'd3,32'd3,width_tick,32'd1,32'h01010101};
        expect_core_record(target,{16'd0,first_tick,32'd0,8'h01,target,16'h0101});
        check(dut.record_valid===1 && dut.snapshot_valid===3 && dut.phase===6'h24 &&
              dut.mailbox_counts===counts,"three records held before serial ACK");

        fork
            transact(8'h41,target,0,0,0,0,0);
            begin
                // From CS rising, two synchronizer edges, link publication,
                // accept, framing, nine CRC edges and dispatch put ACK on
                // edge 16. GPIO 6 releases WAIT two ticks before the fault.
                @(posedge host_cs_n);
                fault_tick=dut.timestamp+15+delta;
                for (step=1;step<=18;step=step+1) begin
                    @(posedge clk);
                    check(dut.control_req===(step==16),"single control pulse on edge 16");
                    if (step==16)
                        check(dut.control_op===5 && dut.control_core===target &&
                              dut.snapshot_valid===3 && dut.snapshot_cause===8'h11 &&
                              dut.snapshot_timestamp==={first_tick,first_tick},
                              "ACK selects the target while both original records are held");
                    @(negedge clk);
                    // Distinguish the failure's pin byte from both adjacent samples.
                    if (step==11+delta) pins_in=8'h41;
                    if (step==12+delta) pins_in=8'h11;
                    if (step==13+delta) pins_in=8'ha1;
                    if (step==14+delta) pins_in=8'h01;
                    if (step==16+delta)
                        check(dut.timestamp===fault_tick+1 && dut.pc==={17'd5,17'd5} &&
                              dut.wait_result===(target ? 4'b1001 : 4'b0110) && dut.mailbox_counts===5,
                              "SEND sees full while peer pops one word on the planned edge");
                    if (step==16)
                        check(dut.snapshot_valid[target]===(delta==0),
                              "only a coincident failure leaves a valid target on ACK");
                end
            end
        join

        // Defer the target read until three independent queries finish.
        // Both engines have halted. The live queues now hold one word each.
        check(dut.running===0,"both cores halted after collision");
        transact(8'h50,8'hff,0,0,0,0,2);
        check({rx[7],rx[6]}===16'h0101,"live counts after peer pop");
        expect_core_record(peer,{16'd0,first_tick,32'd0,8'h01,peer,16'h0101});
        transact(8'h62,8'hff,0,0,0,0,24);
        for (b=0;b<24;b=b+1)
            check(rx[6+b]===expected_monitor[8*b +: 8],"WIDTH record survives core ACK and HALT");
        expected_target=0;
        if (delta>=0)
            expected_target={6'd0,counts[3:2],6'd0,counts[1:0],fault_tick,32'd4,8'ha1,target,16'h0801};
        expect_core_record(target,expected_target);
        finish_case();
    end
endtask
