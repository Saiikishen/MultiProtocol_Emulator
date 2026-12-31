// SPDX-License-Identifier: Apache-2.0
// Drive the synchronous control port and real SRAMs. No force or DUT backdoors.
`timescale 1ns/1ps
`default_nettype none
module tb_capacity;
    localparam UART = 0, SPI = 1, I2C = 2;
    `include "capacity.vh"

    reg clk = 0, rst_n = 1, control_req = 0, host_req = 0;
    reg [7:0] pins_in = 0;
    reg [31:0] timestamp = 0, control_value = 0, host_wdata = 0;
    reg [2:0] control_op = 0;
    reg [1:0] control_core = 0, host_core = 0;
    reg host_write = 0, host_data_space = 0;
    reg [15:0] host_addr = 0;
    wire [7:0] pins_out, pins_oe;
    wire [1:0] running, snapshot_valid;
    wire control_ack, control_error, host_ack, host_error;
    wire [31:0] host_rdata;

    mpe_dual_core dut (
        .clk(clk), .rst_n(rst_n), .pins_in(pins_in), .timestamp(timestamp),
        .control_req(control_req), .control_op(control_op), .control_core(control_core),
        .control_value(control_value), .control_ack(control_ack), .control_error(control_error),
        .host_req(host_req), .host_core(host_core), .host_write(host_write),
        .host_data_space(host_data_space), .host_addr(host_addr), .host_wdata(host_wdata),
        .host_ack(host_ack), .host_error(host_error), .host_rdata(host_rdata),
        .pins_out(pins_out), .pins_oe(pins_oe), .running(running), .snapshot_valid(snapshot_valid)
    );

    task tick;
        begin
            // 20 MHz system clock for the assembled timing profiles.
            #25 clk = 1;
            #1;
            if ({control_ack, host_ack, control_error, host_error} !== {control_req, host_req, 2'b00})
                $fatal(1, "Bad host response at %d", timestamp);
            if (snapshot_valid !== 0 || ^{pins_oe, pins_out, running} === 1'bx)
                $fatal(1, "Core fault or unknown state at %d", timestamp);
            #24 clk = 0;
            timestamp = timestamp + 1;
        end
    endtask

    task command(input [2:0] op, input [1:0] core, input [31:0] value);
        begin
            control_req = 1;
            control_op = op;
            control_core = core;
            control_value = value;
            tick;
            control_req = 0;
        end
    endtask

    reg [31:0] firmware [0:255];
    reg [31:0] bank [0:511];  // initial data, expected final data
    reg [31:0] sda [0:SDA_RISES-1];

    task transfer(input integer core, input string image, input integer words,
                  input integer ownership, input string data_file, input reg write);
        integer i;
        reg [31:0] expected;
        begin
            $readmemh(image, firmware, 0, words-1);
            $readmemh(data_file, bank);
            if (write) command(0, core, 0);
            host_core = core;
            host_write = write;
            for (i = 0; i < words + 256; i = i + 1) begin
                if (write && i == words) begin
                    command(1, core, words);
                    command(2, core, ownership);
                end
                host_req = 1;
                host_data_space = i >= words;
                host_addr = i < words ? i : i - words;
                expected = i < words ? firmware[i] : bank[i - words + (write ? 0 : 256)];
                if (^expected === 1'bx) $fatal(1, "%s missing fixture word %d", data_file, i);
                // On reads an accidental write-data echo must fail comparison.
                host_wdata = write ? expected : ~expected;
                tick;
                host_req = 0;
                if (!write && host_rdata !== expected)
                    $fatal(1, "%s core %d data=%b addr=%d expected=%h got=%h",
                           data_file, core, host_data_space, host_addr, expected, host_rdata);
            end
        end
    endtask

    task memories(input string name, input integer protocol, input reg write);
        case (protocol)
            UART: begin
                transfer(0, "tx.hex", TX_WORDS, 1, {name, "_tx.hex"}, write);
                transfer(1, "rx.hex", RX_WORDS, 0, {name, "_rx.hex"}, write);
            end
            SPI: transfer(0, "spi.hex", SPI_WORDS, 11, {name, ".hex"}, write);
            I2C: transfer(0, "i2c.hex", I2C_WORDS, 'h303, {name, ".hex"}, write);
        endcase
    endtask

    task run_case(input string name, input integer protocol, input reg legal);
        integer ticks, rises, starts, stops;
        reg last_clock, release_sda, selected;
        begin
            rst_n = 0;
            pins_in = protocol == I2C ? 3 : protocol == UART ? 2 : 0;
            tick;
            rst_n = 1;
            memories(name, protocol, 1);
            $readmemh("sda.hex", sda);
            if (protocol == UART) command(6, 3, 0);
            else command(3, 0, 0);
            if (running !== (protocol == UART ? 3 : 1)) $fatal(1, "%s failed to start", name);
            ticks = 0;
            rises = 0;
            starts = 0;
            stops = 0;
            last_clock = protocol == I2C;
            release_sda = 1;
            selected = 0;
            while (running != 0) begin
                tick;
                ticks = ticks + 1;
                if (ticks > (legal ? 600000 : 128)) $fatal(1, "%s timeout", name);
                if (!legal && (protocol == UART ? pins_oe[0] && !pins_out[0] : pins_oe != 0))
                    $fatal(1, "%s started an oversized transfer", name);
                case (protocol)
                    UART: pins_in[1] = !pins_oe[0] || pins_out[0];
                    SPI: begin
                        pins_in[2] = !pins_out[1];
                        if (!selected && pins_oe[3] && !pins_out[3]) starts = starts + 1;
                        if (selected && pins_oe[3] && pins_out[3]) stops = stops + 1;
                        selected = pins_oe[3] && !pins_out[3];
                        if (!last_clock && pins_oe[0] && pins_out[0]) begin
                            if (pins_oe != 11 || !selected || rises >= 254*8 ||
                                pins_out[1] !== bank[1+rises/8][7-rises%8])
                                $fatal(1, "%s SPI sample %d", name, rises);
                            rises = rises + 1;
                        end
                        last_clock = pins_oe[0] && pins_out[0];
                    end
                    I2C: begin
                        // Target changes SDA only while SCL is low. Include the
                        // SCL rises for repeated START and STOP in the trace.
                        if ((pins_oe & pins_out) != 0) $fatal(1, "I2C driven high");
                        if (pins_oe[0]) release_sda = sda[rises][0];
                        else if (!last_clock) begin
                            if (rises >= SDA_RISES || !pins_oe[1] !== sda[rises][1])
                                $fatal(1, "%s I2C sample %d", name, rises);
                            rises = rises + 1;
                        end else if (pins_in[1] && pins_oe[1]) starts = starts + 1;
                        else if (!pins_in[1] && !pins_oe[1] && release_sda) stops = stops + 1;
                        pins_in[1:0] = {!pins_oe[1] && release_sda, !pins_oe[0]};
                        last_clock = pins_in[0];
                    end
                endcase
            end
            if (pins_oe !== 0) $fatal(1, "%s did not release pins", name);
            if (legal && protocol == SPI && (rises != 254*8 || starts != 1 || stops != 1))
                $fatal(1, "SPI rises=%d selects=%d deselects=%d", rises, starts, stops);
            if (legal && protocol == I2C && (rises != SDA_RISES || starts != 2 || stops != 1))
                $fatal(1, "I2C rises=%d starts=%d stops=%d", rises, starts, stops);
            memories(name, protocol, 0);
            $display("PASS %s ticks=%0d", name, ticks);
        end
    endtask
endmodule
`default_nettype wire
