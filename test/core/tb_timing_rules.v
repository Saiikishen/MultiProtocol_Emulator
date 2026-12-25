// SPDX-License-Identifier: Apache-2.0
`timescale 1ns/1ps
`default_nettype none
module tb_timing_rules;
    reg clk = 0;
    reg rst_n = 1;
    reg armed, start_level, response_level, i2c;
    reg [7:0] pins;
    reg [2:0] pin_a, pin_b, enable;
    reg [15:0] width_min, width_max, window_min, window_max, deadline;
    wire [2:0] hits;
    wire [16:0] width_interval, window_interval;

    mpe_timing_rules dut (
        .clk(clk), .rst_n(rst_n), .armed(armed), .pins(pins),
        .pin_a(pin_a), .pin_b(pin_b), .start_level(start_level),
        .response_level(response_level), .i2c(i2c), .enable(enable),
        .width_min(width_min), .width_max(width_max),
        .window_min(window_min), .window_max(window_max), .deadline(deadline),
        .hits(hits), .width_interval(width_interval), .window_interval(window_interval)
    );

    string path, count_text;
    integer handle, count, row, i, n;
    reg [2047:0] line;
    reg [63:0] field [0:18];
    reg [7:0] extra;
    reg [2:0] expected_hits;
    reg [16:0] expected_width, expected_window;
    reg [31:0] case_id, tick;

    // Read wide values first so malformed vectors cannot silently truncate.
    function integer bits_in;
        input integer column;
        case (column)
            0, 1, 5, 6, 7: bits_in = 1;
            2: bits_in = 8;
            3, 4, 8, 14: bits_in = 3;
            9, 10, 11, 12, 13: bits_in = 16;
            15, 16: bits_in = 17;
            default: bits_in = 32;
        endcase
    endfunction

    initial begin
        if (!$value$plusargs("VECTORS=%s", path) || !path.len())
            $fatal(1, "TIMING_RULES_FAIL missing +VECTORS=path");
        if (!$value$plusargs("COUNT=%s", count_text) || !count_text.len())
            $fatal(1, "TIMING_RULES_FAIL missing +COUNT=rows");
        count = 0;
        for (i = 0; i < count_text.len(); i = i + 1) begin
            if (count_text[i] < "0" || count_text[i] > "9" ||
                count > 214748364 || (count == 214748364 && count_text[i] > "7"))
                $fatal(1, "TIMING_RULES_FAIL invalid +COUNT");
            count = count * 10 + (count_text[i] - "0");
        end
        if (count == 0) $fatal(1, "TIMING_RULES_FAIL empty trace");
        handle = $fopen(path, "r");
        if (!handle) $fatal(1, "TIMING_RULES_FAIL cannot open %s", path);
        #1;
        for (row = 0; row < count; row = row + 1) begin
            // One line per tick. A short row must never borrow from the next.
            n = $fgets(line, handle);
            if (!n || n >= 256)
                $fatal(1, "TIMING_RULES_FAIL missing or oversized row=%0d", row);
            n = $sscanf(line, "%h %h %h %h %h %h %h %h %h %h %h %h %h %h %h %h %h %h %h %s",
                field[0], field[1], field[2], field[3], field[4], field[5], field[6],
                field[7], field[8], field[9], field[10], field[11], field[12], field[13],
                field[14], field[15], field[16], field[17], field[18], extra);
            if (n != 19) $fatal(1, "TIMING_RULES_FAIL malformed row=%0d fields=%0d", row, n);
            for (i = 0; i < 19; i = i + 1)
                if ((^field[i] === 1'bx) || (field[i] >> bits_in(i)))
                    $fatal(1, "TIMING_RULES_FAIL invalid row=%0d column=%0d", row, i);
            if (row == 0 && field[0]) $fatal(1, "TIMING_RULES_FAIL first row must reset");

            rst_n = field[0]; armed = field[1]; pins = field[2];
            pin_a = field[3]; pin_b = field[4]; start_level = field[5];
            response_level = field[6]; i2c = field[7]; enable = field[8];
            width_min = field[9]; width_max = field[10];
            window_min = field[11]; window_max = field[12]; deadline = field[13];
            expected_hits = field[14]; expected_width = field[15]; expected_window = field[16];
            case_id = field[17]; tick = field[18];
            #5 clk = 1;
            #1;
            if (hits !== expected_hits || width_interval !== expected_width ||
                window_interval !== expected_window)
                $fatal(1, "TIMING_RULES_FAIL row=%0d case=%0d tick=%0d hits/width/window expected=%b/%0d/%0d actual=%b/%0d/%0d",
                       row, case_id, tick, expected_hits, expected_width, expected_window,
                       hits, width_interval, window_interval);
            #4 clk = 0;
        end
        if ($fgets(line, handle)) $fatal(1, "TIMING_RULES_FAIL extra rows after %0d", count);
        $fclose(handle);
        $display("TIMING_RULES_PASS rows=%0d", row);
        $finish(0);
    end
endmodule
`default_nettype wire
