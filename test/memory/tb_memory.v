`timescale 1ns/1ps
`default_nettype none

// Independent transaction scoreboard against the pinned IHP FUNCTIONAL model.
// This test does not substitute a RAM implementation or verify a CPU/SPI engine.
module tb_memory;
    reg clk = 0;
    reg rst_n = 0;
    reg [1:0] core_running = 0;
    reg [1:0] core_req = 0;
    reg [1:0] core_write = 0;
    reg [1:0] core_data_space = 0;
    reg [31:0] core_addr = 0;
    reg [63:0] core_wdata = 0;
    wire [1:0] core_ack, core_error;
    wire [63:0] core_rdata;
    reg host_req = 0;
    reg host_write = 0;
    reg host_data_space = 0;
    reg [1:0] host_core = 0;
    reg [15:0] host_addr = 0;
    reg [31:0] host_wdata = 0;
    wire host_ack, host_error;
    wire [31:0] host_rdata;

    mpe_dual_memory dut (
        .clk(clk), .rst_n(rst_n), .core_running(core_running),
        .core_req(core_req), .core_write(core_write),
        .core_data_space(core_data_space), .core_addr(core_addr),
        .core_wdata(core_wdata), .core_ack(core_ack),
        .core_error(core_error), .core_rdata(core_rdata),
        .host_req(host_req), .host_write(host_write),
        .host_data_space(host_data_space), .host_core(host_core),
        .host_addr(host_addr), .host_wdata(host_wdata),
        .host_ack(host_ack), .host_error(host_error), .host_rdata(host_rdata)
    );

    // Preserve X in unwritten words and in the unused upper data halfword.
    reg [31:0] reference_words [0:1023];
    reg [31:0] rng = 32'h1badf00d;
    integer checks = 0;
    integer cases = 0;
    integer cycles = 0;
    integer i, bank, space;
    reg [31:0] random_value;
    reg [31:0] held_host_data;
    reg [63:0] held_core_data;

    task check;
        input condition;
        input [8*100-1:0] description;
        begin
            checks = checks + 1;
            if (condition !== 1'b1) begin
                $display("MEMORY_RTL_FAIL cycle=%0d check=%0d %0s", cycles, checks, description);
                $fatal(1);
            end
        end
    endtask

    task passed;
        input [8*100-1:0] name;
        begin
            cases = cases + 1;
            $display("CASE_PASS %0s", name);
        end
    endtask

    task idle;
        begin
            core_req = 0;
            core_write = 0;
            core_data_space = 0;
            core_addr = 0;
            core_wdata = 0;
            host_req = 0;
            host_write = 0;
            host_data_space = 0;
            host_core = 0;
            host_addr = 0;
            host_wdata = 0;
        end
    endtask

    // Each call accepts the inputs currently stable in the low clock phase.
    // Compare after the sampling edge and NBA updates, before another edge.
    task run_cycle;
        reg [1:0] expected_ack, expected_error;
        reg [63:0] expected_data;
        reg expected_host_ack, expected_host_error;
        reg [31:0] expected_host_data;
        integer lane, address, offset;
        begin
            expected_ack = 0;
            expected_error = 0;
            expected_data = 0;
            expected_host_ack = 0;
            expected_host_error = 0;
            expected_host_data = 0;
            if (rst_n) begin
                for (lane = 0; lane < 2; lane = lane + 1) begin
                    address = core_addr[lane*16 +: 16];
                    if (core_req[lane]) begin
                        if (!core_running[lane] || address > 255 ||
                            (core_write[lane] && !core_data_space[lane]))
                            expected_error[lane] = 1;
                        else begin
                            expected_ack[lane] = 1;
                            offset = lane*512 + (core_data_space[lane] ? 256 : 0) + address;
                            if (core_write[lane])
                                reference_words[offset][15:0] = core_wdata[lane*32 +: 16];
                            else if (core_data_space[lane])
                                expected_data[lane*32 +: 32] = {16'h0000, reference_words[offset][15:0]};
                            else
                                expected_data[lane*32 +: 32] = reference_words[offset];
                        end
                    end
                end
                if (host_req) begin
                    if (host_core > 1)
                        expected_host_error = 1;
                    else if (core_running[host_core] || host_addr > 255)
                        expected_host_error = 1;
                    else begin
                        expected_host_ack = 1;
                        offset = host_core*512 + (host_data_space ? 256 : 0) + host_addr;
                        if (host_write) begin
                            if (host_data_space)
                                reference_words[offset][15:0] = host_wdata[15:0];
                            else
                                reference_words[offset] = host_wdata;
                        end else if (host_data_space)
                            expected_host_data = {16'h0000, reference_words[offset][15:0]};
                        else
                            expected_host_data = reference_words[offset];
                    end
                end
            end
            #5 clk = 1;
            #1;
            cycles = cycles + 1;
            check(core_ack === expected_ack, "core acknowledgments match accepted requests");
            check(core_error === expected_error, "core rejections match ownership/address/access policy");
            check(core_rdata === expected_data, "core read response matches independent memory scoreboard");
            check(host_ack === expected_host_ack, "host acknowledgment matches accepted request");
            check(host_error === expected_host_error, "host error matches rejected request");
            check(host_rdata === expected_host_data, "host read response matches independent memory scoreboard");
            #4 clk = 0;
        end
    endtask

    task host_access;
        input [1:0] selected;
        input writing;
        input data_space;
        input [15:0] address;
        input [31:0] value;
        begin
            idle;
            host_req = 1;
            host_core = selected;
            host_write = writing;
            host_data_space = data_space;
            host_addr = address;
            host_wdata = value;
            run_cycle;
        end
    endtask

    task next_random;
        begin
            // Explicit xorshift32 makes the seed reproducible across simulators.
            rng = rng ^ (rng << 13);
            rng = rng ^ (rng >> 17);
            rng = rng ^ (rng << 5);
            random_value = rng;
        end
    endtask

    initial begin
        // Watchdog also catches a testbench change that accidentally hangs.
        #1000000;
        $fatal(1, "MEMORY_RTL_FAIL watchdog");
    end

    initial begin
        idle;
        // Explicitly assert reset after t=0 so every async-reset block sees it.
        #1 rst_n = 1;
        #1 rst_n = 0;
        run_cycle;
        rst_n = 1;
        host_access(0, 0, 0, 17, 0);
        check(host_rdata === 32'hxxxxxxxx, "unwritten program word remains unknown");
        host_access(1, 0, 1, 31, 0);
        check(host_rdata === 32'h0000xxxx, "unknown data low half is zero extended");
        passed("unknown_memory_and_reset_control");

        for (bank = 0; bank < 2; bank = bank + 1) begin
            host_access(bank, 1, 0, 0, 32'hc0010000 + bank);
            host_access(bank, 1, 0, 255, 32'hdeadff00 + bank);
            host_access(bank, 1, 1, 0, 32'haaaa1000 + bank);
            host_access(bank, 1, 1, 255, 32'hbbbb2000 + bank);
            host_access(bank, 0, 0, 0, 0);
            check(host_rdata === (32'hc0010000 + bank), "first program word uses all 32 bits");
            host_access(bank, 0, 0, 255, 0);
            check(host_rdata === (32'hdeadff00 + bank), "last program word is independent of data window");
            host_access(bank, 0, 1, 0, 0);
            check(host_rdata === (32'h00001000 + bank), "first data word ignores high write bits");
            host_access(bank, 0, 1, 255, 0);
            check(host_rdata === (32'h00002000 + bank), "last data word reads zero extended");
        end
        check(dut.banks[0].bank.sram.i_SRAM_1P_behavioral_bm_bist.memory[256][31:16] === 16'hxxxx,
              "data writes preserve unknown upper half in bank zero");
        check(dut.banks[1].bank.sram.i_SRAM_1P_behavioral_bm_bist.memory[511][31:16] === 16'hxxxx,
              "data writes preserve unknown upper half in bank one");
        // Seed padding only to check preservation of a known sentinel. This is
        // a test-only deposit, not a proposed hardware initialization feature.
        dut.banks[0].bank.sram.i_SRAM_1P_behavioral_bm_bist.memory[256][31:16] = 16'hbeef;
        reference_words[256][31:16] = 16'hbeef;
        host_access(0, 1, 1, 0, 32'hffff1234);
        check(dut.banks[0].bank.sram.i_SRAM_1P_behavioral_bm_bist.memory[256] === 32'hbeef1234,
              "data bit mask preserves a known high-half sentinel");
        passed("program_data_boundaries_and_write_masks");

        for (bank = 0; bank < 2; bank = bank + 1) begin
            for (space = 0; space < 2; space = space + 1) begin
                host_access(bank, 1, space, 256, 32'hbad0bad0);
                host_access(bank, 0, space, 256, 0);
                host_access(bank, 1, space, 65535, 32'hbad1bad1);
                host_access(bank, 0, space, 65535, 0);
                host_access(bank, 0, space, 0, 0);
                host_access(bank, 0, space, 255, 0);
            end
        end
        host_access(2, 1, 0, 0, 32'hbaad0002);
        host_access(3, 1, 1, 255, 32'hbaad0003);
        host_access(2, 0, 0, 0, 0);
        host_access(3, 0, 1, 255, 0);
        host_access(0, 0, 0, 0, 0);
        host_access(1, 0, 1, 255, 0);
        passed("host_address_and_selector_rejection_without_aliasing");

        // Both cores fetch independent words on the same edge.
        idle;
        core_running = 3;
        core_req = 3;
        core_addr = {16'd255, 16'd0};
        run_cycle;
        check(core_rdata === 64'hdeadff01c0010000, "both SRAMs return independently on the same edge");
        // Invalid core addresses must not wrap; core ST cannot modify program.
        core_addr = {16'hffff, 16'd256};
        core_write = 3;
        core_data_space = 3;
        core_wdata = 64'hbad0bad0bad1bad1;
        run_cycle;
        core_write = 0;
        run_cycle;
        core_addr = 0;
        core_data_space = 0;
        core_write = 3;
        run_cycle;
        core_write = 0;
        run_cycle;
        check(core_rdata === 64'hc0010001c0010000, "rejected core writes preserve both program banks");
        passed("simultaneous_core_reads_and_rejected_program_writes");

        core_write = 3;
        core_data_space = 3;
        core_addr = {16'd37, 16'd37};
        core_wdata = 64'hbeefd00dabcd4567;
        run_cycle;
        check(core_rdata === 0, "store acknowledgments do not expose stale read data");
        core_write = 0;
        run_cycle;
        check(core_rdata === 64'h0000d00d00004567, "core data stores use low halves and load on the next edge");
        core_req = 0;
        run_cycle;
        core_req = 3;
        core_data_space = 0;
        core_addr = 0;
        run_cycle;
        passed("core_data_store_load_and_idle_schedule");

        // A forbidden host write cannot disturb a running owner's read.
        host_req = 1;
        host_write = 1;
        host_core = 0;
        host_addr = 0;
        host_wdata = 32'hffffffff;
        run_cycle;
        check(core_ack === 2'b11 && host_error, "running cores complete while host is rejected");
        // Opposite ownership: stopped core requests are rejected, host accepted.
        core_running = 0;
        host_wdata = 32'hf00dcafe;
        run_cycle;
        check(core_error === 2'b11 && host_ack, "stopped-core requests cannot block host access");
        idle;
        run_cycle;
        passed("owner_priority_and_idle_response_clear");

        host_access(0, 0, 0, 0, 0);
        held_host_data = host_rdata;
        // Change all request selectors after the accepted edge. The response
        // must keep its original bank, space and read qualifier until next edge.
        host_req = 0;
        host_core = 1;
        host_data_space = 1;
        host_write = 1;
        host_addr = 255;
        #1;
        check(host_ack && host_rdata === held_host_data, "host response is selected by sampled request");
        run_cycle;
        check(!host_ack && host_rdata === 0, "read response ends on the next inactive edge");
        core_running = 3;
        idle;
        core_req = 3;
        core_addr = {16'd255, 16'd0};
        run_cycle;
        held_core_data = core_rdata;
        core_req = 0;
        core_write = 3;
        core_data_space = 3;
        core_addr = 0;
        #1;
        check(core_ack === 3 && core_rdata === held_core_data, "core response ignores post-edge request changes");
        run_cycle;
        // Back-to-back read requests switch space without an extra output stage.
        idle;
        core_req = 3;
        core_addr = {16'd0, 16'd255};
        run_cycle;
        core_data_space = 3;
        run_cycle;
        check(core_rdata === 64'h0000100100002000, "data read appears after its own sampling edge");
        passed("synchronous_read_latency_and_captured_response_selection");

        // Reset between request setup and its sampling edge suppresses writes.
        core_running = 0;
        idle;
        host_req = 1;
        host_write = 1;
        host_wdata = 32'hbadbad00;
        #1 rst_n = 0;
        #1;
        check(host_ack === 0 && host_error === 0 && core_ack === 0 && core_error === 0,
              "reset asynchronously clears valid and error responses");
        check(host_rdata === 0 && core_rdata === 0, "reset suppresses read data qualification");
        run_cycle;
        idle;
        rst_n = 1;
        host_access(0, 0, 0, 0, 0);
        check(host_rdata === 32'hf00dcafe, "reset does not erase program SRAM or commit blocked write");
        host_access(0, 0, 1, 0, 0);
        check(host_rdata === 32'h00001234, "reset retains initialized data memory");
        // Reset after a read is accepted clears response immediately.
        rst_n = 0;
        #1;
        check(host_ack === 0 && host_rdata === 0, "reset cancels an outstanding read response");
        idle;
        run_cycle;
        rst_n = 1;
        passed("reset_blocks_access_clears_responses_and_retains_sram");

        // Core 0 reads on every edge; host fills core 1 without adding bubbles.
        core_running = 1;
        for (i = 0; i < 64; i = i + 1) begin
            idle;
            core_req = 1;
            core_addr = 0;
            host_req = 1;
            host_write = 1;
            host_core = 1;
            host_addr = i;
            host_wdata = 32'hb1000000 + i;
            run_cycle;
            check(core_ack[0] && core_rdata[31:0] === 32'hf00dcafe && host_ack,
                  "peer loading does not stall or corrupt a running core read");
        end
        // Swap ownership between edges and read the last newly loaded word.
        idle;
        core_running = 2;
        core_req = 2;
        core_addr = {16'd63, 16'd0};
        host_req = 1;
        host_core = 0;
        host_data_space = 1;
        run_cycle;
        check(core_rdata[63:32] === 32'hb100003f && host_rdata === 32'h00001234,
              "ownership handoff uses the newly selected owner on the next edge");
        passed("peer_host_load_isolation_and_owner_handoff");

        // Initialize every legal location so randomized reads have a complete,
        // independently maintained reference. No hierarchical writes here.
        core_running = 0;
        for (bank = 0; bank < 2; bank = bank + 1)
            for (space = 0; space < 2; space = space + 1)
                for (i = 0; i < 256; i = i + 1)
                    host_access(bank, 1, space, i, 32'h5a000000 + bank*65536 + space*4096 + i);
        for (i = 0; i < 500; i = i + 1) begin
            idle;
            next_random;
            core_running = random_value[1:0];
            core_req = random_value[3:2];
            core_write = random_value[5:4];
            core_data_space = random_value[7:6];
            host_req = random_value[8];
            host_write = random_value[9];
            host_data_space = random_value[10];
            host_core = (random_value[15:12] == 0) ? 2'd3 : {1'b0, random_value[11]};
            next_random;
            core_addr = {8'h00, random_value[7:0], 8'h00, random_value[15:8]};
            if (random_value[19:16] == 0) core_addr[15:0] = 16'h0100;
            if (random_value[23:20] == 0) core_addr[31:16] = 16'hffff;
            host_addr = (random_value[27:24] == 0) ? 16'h0100 : {8'h00, random_value[31:24]};
            next_random;
            core_wdata[31:0] = random_value;
            next_random;
            core_wdata[63:32] = random_value;
            next_random;
            host_wdata = random_value;
            run_cycle;
        end
        // Read every location back, catching rejected writes that only become
        // visible much later and ensuring all boundary words remain reachable.
        core_running = 0;
        for (bank = 0; bank < 2; bank = bank + 1)
            for (space = 0; space < 2; space = space + 1)
                for (i = 0; i < 256; i = i + 1)
                    host_access(bank, 0, space, i, 0);
        passed("seeded_mixed_requests_and_complete_readback");
        idle;
        run_cycle;
        $display("MEMORY_RTL_PASS cases=%0d checks=%0d randomized_cycles=500 seed=0x1badf00d", cases, checks);
        $finish;
    end
endmodule

`default_nettype wire
